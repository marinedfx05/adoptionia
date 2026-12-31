"""Lance le nettoyage complet : brut S3 -> propre S3, avec contrôles qualité (Pandera) et zone des rejets."""
import os
from dotenv import load_dotenv

SEUIL_REJETS = 0.20          # plus de 20 % de fichiers bruts rejetés : la source a sûrement changé de format


def clean_with_checks():
    """Brut -> contrôle -> nettoyage -> contrôle. Les lignes invalides partent dans rejected/ (Dead Letter Queue).
    Utilisée aussi par etl/rebuild.py : les deux chemins appliquent exactement les mêmes contrôles."""
    from etl.extract import load_raw_hn
    from etl.transform import clean_hn
    from etl.schemas import raw_schema, clean_schema, validate_or_reject
    from monitoring.alerts import alert

    raw = load_raw_hn()
    for col in ["comment_text", "author", "story_title", "created_at", "_ingested_at"]:
        if col not in raw.columns:
            raw[col] = None                          # une colonne absente devient vide -> lignes rejetées proprement
    n_raw = len(raw)
    raw = validate_or_reject(raw, raw_schema, "raw")
    clean, stats = clean_hn(raw)
    n_clean = len(clean)
    clean = validate_or_reject(clean, clean_schema, "clean")
    # Comptage lisible de haut en bas : lus -> rejetés au brut -> étapes du nettoyage -> rejetés au propre
    stats = {"bruts_lus": n_raw, "rejetes_brut": n_raw - len(raw), **stats,
             "rejetes_propre": n_clean - len(clean), "verbatims_propres": len(clean)}
    rejected_rate = stats["rejetes_brut"] / max(n_raw, 1)
    if rejected_rate > SEUIL_REJETS:
        alert(f"{rejected_rate:.0%} des fichiers bruts rejetés : voir rejected/ dans S3 (runbook, fiche 3)")
    return clean, stats


def main(ctx: dict | None = None) -> dict:
    """Étape « clean » du runner : recalcule Silver en entier depuis Bronze. Renvoie les comptes."""
    # On vérifie le .env AVANT d'importer extract/load, qui se connectent à S3 dès leur import
    load_dotenv()
    for variable in ("S3_BUCKET", "HASH_SALT"):
        if not os.environ.get(variable):
            raise SystemExit(f"{variable} manque dans le .env (HASH_SALT : sans lui, les pseudos hachés seraient retrouvables).")
    from etl.load import save_parquet

    clean, stats = clean_with_checks()
    save_parquet(clean, "clean/verbatims.parquet")
    print("\nLignes restantes après chaque étape :")
    for etape, n in stats.items():
        print(f"  {etape:25s} {n}")
    return {"rows_in": stats["bruts_lus"], "rows_out": len(clean)}

if __name__ == "__main__":
    main()
