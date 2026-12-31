"""Classe les verbatims propres qui ne le sont pas encore et sauvegarde clean/classified.parquet."""
import os, time
import pandas as pd
from dotenv import load_dotenv
from rag.classify import classify
from etl.load import save_parquet
from etl.schemas import classified_schema, validate_or_reject

load_dotenv()
B = os.environ["S3_BUCKET"]
LIMIT = int(os.environ.get("CLASSIFY_LIMIT", "200"))     # maximum par lancement
FIELDS = ["adkar_stage", "friction", "theme", "sentiment", "justification", "prompt_version"]

def main(ctx: dict | None = None) -> dict:
    """Étape « classify » du runner. Renvoie le nombre de textes envoyés au LLM et de classements gardés."""
    clean = pd.read_parquet(f"s3://{B}/clean/verbatims.parquet")
    try:
        old = pd.read_parquet(f"s3://{B}/clean/classified.parquet")
    except FileNotFoundError:                            # premier lancement : rien de classé
        # Toute autre erreur (coupure S3, droits) arrête le script : sinon l'historique serait écrasé
        old = pd.DataFrame(columns=["verbatim_id"])
    todo = clean[~clean["verbatim_id"].isin(old["verbatim_id"])].head(LIMIT)
    print(f"{len(old)} déjà classés, {len(todo)} à classer maintenant")
    rows = []
    for i, row in enumerate(todo.to_dict("records"), 1):
        out = classify(row["text"])
        rows.append({**row, **{k: out.get(k) for k in FIELDS}})
        print(f"{i}/{len(todo)} -> {out['adkar_stage']}")
        time.sleep(1)
    # Contrôle de la sortie du LLM : une réponse hors liste (ex. "error") part dans rejected/ et n'est pas
    # enregistrée comme classée -> le verbatim sera réessayé automatiquement au prochain lancement
    new = validate_or_reject(pd.DataFrame(rows), classified_schema, "classified") if rows else pd.DataFrame()
    result = pd.concat([old, new], ignore_index=True)
    result["friction"] = result["friction"].astype("boolean")   # vrai/faux/inconnu
    save_parquet(result, "clean/classified.parquet")
    print(result["adkar_stage"].value_counts())
    return {"rows_in": len(todo), "rows_out": len(new)}

if __name__ == "__main__":
    main()
