"""Classe les verbatims propres qui ne le sont pas encore et sauvegarde clean/classified.parquet."""
import os, time
import pandas as pd
from dotenv import load_dotenv
from rag.classify import classify
from rag.index import index_knowledge
from rag.store import get_collection
from etl.load import save_parquet
from etl.schemas import classified_schema, validate_or_reject

load_dotenv()
B = os.environ["S3_BUCKET"]
LIMIT = int(os.environ.get("CLASSIFY_LIMIT", "200"))     # maximum par lancement
FIELDS = ["adkar_stage", "friction", "theme", "sentiment", "justification", "prompt_version", "llm_model"]

def as_bool(value):
    """friction : le LLM écrit parfois "true" au lieu de true. Toute autre valeur devient « inconnu » (None)."""
    return {"true": True, "false": False}.get(str(value).strip().lower())

def as_text(value):
    """Le LLM renvoie parfois une liste au lieu d'un texte : le fichier Parquet n'accepte pas le mélange."""
    if value is None:
        return None
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)

def classify_row(row: dict) -> dict:
    """Le verbatim + la réponse du LLM, avec un type fixe par champ."""
    out = classify(row["text"])
    return {**row, **{k: as_bool(out.get(k)) if k == "friction" else as_text(out.get(k)) for k in FIELDS}}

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
    if todo.empty:
        return {"rows_in": 0, "rows_out": 0}
    if get_collection("adkar_knowledge").count() == 0:   # serveur neuf : sans le guide, le LLM classerait sans repères
        print("Sections ADKAR indexées avant la classification :", index_knowledge())

    rows, outage = [], None
    for i, row in enumerate(todo.to_dict("records"), 1):
        try:
            rows.append(classify_row(row))
        except Exception as e:                           # panne : on garde les classements déjà payés, puis on échoue
            outage = e
            break
        print(f"{i}/{len(todo)} -> {rows[-1]['adkar_stage']}")
        time.sleep(1)
    # Contrôle de la sortie du LLM : une réponse hors liste (ex. "error") part dans rejected/ et n'est pas
    # enregistrée comme classée -> le verbatim sera réessayé automatiquement au prochain lancement
    new = validate_or_reject(pd.DataFrame(rows), classified_schema, "classified") if rows else pd.DataFrame()
    if len(new):
        result = pd.concat([old, new], ignore_index=True)
        result["friction"] = result["friction"].astype("boolean")   # vrai/faux/inconnu
        save_parquet(result, "clean/classified.parquet")
        print(result["adkar_stage"].value_counts())
    if outage:
        print(f"Panne au texte {len(rows) + 1}/{len(todo)} : {len(new)} classements gardés avant l'arrêt")
        raise outage
    if new.empty:                                        # sinon, un LLM en panne passerait pour une nuit normale
        raise RuntimeError(f"aucune réponse valide du LLM sur {len(todo)} textes")
    return {"rows_in": len(todo), "rows_out": len(new)}

if __name__ == "__main__":
    main()
