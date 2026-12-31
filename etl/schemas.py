"""Règles de qualité des données (Pandera), une par couche, et la zone des rejets (rejected/ = Dead Letter Queue).
Une ligne invalide ne fait pas planter le pipeline : elle est mise de côté dans S3 avec la raison du rejet."""
import time
import pandas as pd
import pandera.pandas as pa
from etl.load import save_parquet

STAGES = ["Awareness", "Desire", "Knowledge", "Ability", "Reinforcement", "none"]

# Couche 1 : le brut a-t-il les champs dont on a besoin ?
raw_schema = pa.DataFrameSchema({
    "objectID":     pa.Column(str, nullable=False, coerce=True),
    "comment_text": pa.Column(str, nullable=False),
    "created_at":   pa.Column(str, nullable=False),
})

# Couche 2 : le propre respecte-t-il le schéma convenu au J3 ? (filet de sécurité : etl/transform.py filtre déjà)
clean_schema = pa.DataFrameSchema({
    "verbatim_id": pa.Column(str, unique=True, nullable=False),
    "source":      pa.Column(str, pa.Check.isin(["hn", "survey"])),
    "text":        pa.Column(str, [
                       pa.Check.str_length(30, 3000),
                       pa.Check(lambda s: ~s.str.contains(r"[\w.+-]+@[\w-]+\.\w+"),
                                error="e-mail non anonymisé"),
                   ]),
    "author_id":   pa.Column(str, pa.Check.str_matches(r"^[0-9a-f]{16}$"),   # pseudo haché (HMAC, J05)
                             nullable=False),
    "lang":        pa.Column(str, pa.Check.isin(["en", "fr"])),
    "created_on":  pa.Column("datetime64[ns, UTC]", coerce=True),
    # Lineage (J04) : aucune ligne propre sans lot ni version des règles
    "batch_id":          pa.Column(str, pa.Check.str_matches(r"^\d{4}-\d{2}-\d{2}$"), nullable=False),
    "transform_version": pa.Column(str, pa.Check.str_matches(r"^v\d+$"), nullable=False),
})

# Couche Gold (J06) : exactement les colonnes du contrat (strict), prêtes pour le modèle de Marine.
# adkar_stage peut être vide : texte pas encore classé par le LLM (le modèle peut quand même le noter).
gold_schema = pa.DataFrameSchema({
    "verbatim_id":       pa.Column(str, unique=True, nullable=False),
    "batch_id":          pa.Column(str, pa.Check.str_matches(r"^\d{4}-\d{2}-\d{2}$"), nullable=False),
    "transform_version": pa.Column(str, pa.Check.str_matches(r"^v\d+$"), nullable=False),
    "text":              pa.Column(str, pa.Check.str_length(30, 3000), nullable=False),
    "lang":              pa.Column(str, pa.Check.isin(["en", "fr"])),
    "created_on":        pa.Column("datetime64[ns, UTC]", coerce=True),
    "adkar_stage":       pa.Column(str, pa.Check.isin(STAGES), nullable=True),
}, strict=True)

# Couche 3 : la réponse du LLM est-elle dans la liste autorisée ? ("error" = le LLM n'a pas répondu)
classified_schema = pa.DataFrameSchema({
    "verbatim_id": pa.Column(str, nullable=False),
    "adkar_stage": pa.Column(str, pa.Check.isin(STAGES)),
})


def validate_or_reject(df: pd.DataFrame, schema: pa.DataFrameSchema, layer: str) -> pd.DataFrame:
    """Garde les lignes valides. Envoie les autres dans rejected/<couche>_<date>.parquet avec la raison du rejet."""
    df = df.reset_index(drop=True)                   # numéros de ligne uniques : indispensable pour retrouver les lignes fautives
    try:
        valid = schema.validate(df, lazy=True)       # lazy=True : liste TOUTES les erreurs d'un coup
        print(f"[{layer}] 0 lignes rejetées sur {len(df)}")   # preuve dans le journal que le contrôle a tourné
        return valid
    except pa.errors.SchemaErrors as err:
        cases = err.failure_cases                    # tableau : quelle ligne, quelle colonne, quelle règle
        # Erreur sans numéro de ligne (ex. colonne absente) = le fichier entier est mal formé :
        # on s'arrête net avec un message clair (l'alerte ETL part), au lieu de tout rejeter en silence.
        structure = cases[cases["index"].isna()]
        if len(structure):
            details = "; ".join(f"{c} ({k})" for c, k in zip(structure["failure_case"], structure["check"]))
            raise ValueError(f"[{layer}] structure invalide, rien n'est écrit : {details}") from None
        reasons = (cases["column"].astype(str) + " : " + cases["check"].astype(str)).groupby(cases["index"]).apply(
            lambda r: "; ".join(sorted(set(r))))      # ex. "text : str_length(30, 3000); lang : isin(['en', 'fr'])"
        bad_idx = reasons.index
        rejected = df.loc[df.index.isin(bad_idx)].copy()
        rejected["reject_reason"] = rejected.index.map(reasons)
        rejected["reject_layer"] = layer
        rejected["rejected_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_parquet(rejected.astype(str), f"rejected/{layer}_{time.strftime('%Y-%m-%d_%H%M%S')}.parquet")
        print(f"[{layer}] {len(rejected)} lignes rejetées sur {len(df)} (raisons : {sorted(set(reasons))})")
        good = df.loc[~df.index.isin(bad_idx)]
        return schema.validate(good) if len(good) else good   # re-vérifie ce qui reste (rien à vérifier si tout est rejeté)
