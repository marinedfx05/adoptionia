"""Gold : Silver + étape ADKAR du LLM, avec exactement les colonnes du contrat (docs/data-contract.md).
C'est le seul fichier que lit le modèle de Marine. Lancer : python -m etl.gold"""
import os
import pandas as pd
from dotenv import load_dotenv

GOLD_KEY = "gold/verbatims_gold.parquet"
GOLD_COLUMNS = ["verbatim_id", "batch_id", "transform_version", "text", "lang", "created_on", "adkar_stage"]


def build_gold(clean: pd.DataFrame, classified: pd.DataFrame) -> pd.DataFrame:
    """Jointure à gauche sur verbatim_id : toutes les lignes de Silver restent, même sans étape ADKAR.
    On ne prend que adkar_stage dans les classements : leurs autres colonnes (batch_id...) viennent de Silver."""
    stages = (classified[["verbatim_id", "adkar_stage"]]
              .drop_duplicates("verbatim_id", keep="last"))      # sécurité : un seul classement par texte
    gold = clean.merge(stages, on="verbatim_id", how="left")
    gold["adkar_stage"] = gold["adkar_stage"].astype(object).where(gold["adkar_stage"].notna(), None)
    return gold[GOLD_COLUMNS]


def read_classified(bucket: str) -> pd.DataFrame:
    """Classements du LLM. Fichier absent (jamais classé) : Gold se fait quand même, sans étape.
    Toute autre erreur (coupure S3, droits) arrête l'étape : on ne publie pas un Gold incomplet sans le savoir."""
    try:
        return pd.read_parquet(f"s3://{bucket}/clean/classified.parquet")
    except FileNotFoundError:
        return pd.DataFrame(columns=["verbatim_id", "adkar_stage"])


def main(ctx: dict | None = None) -> dict:
    """Étape « gold » du runner (J07) : lit Silver et les classements, contrôle, écrit Gold. Renvoie les comptes."""
    load_dotenv()
    from etl.load import save_parquet
    from etl.schemas import gold_schema, validate_or_reject

    bucket = os.environ["S3_BUCKET"]
    clean = pd.read_parquet(f"s3://{bucket}/clean/verbatims.parquet")
    gold = build_gold(clean, read_classified(bucket))
    gold = validate_or_reject(gold, gold_schema, "gold")
    save_parquet(gold, GOLD_KEY)
    n_stage = int(gold["adkar_stage"].notna().sum())
    print(f"Gold : {len(gold)} lignes ({n_stage} avec étape ADKAR, {len(gold) - n_stage} sans)")
    return {"rows_in": len(clean), "rows_out": len(gold)}


if __name__ == "__main__":
    main()
