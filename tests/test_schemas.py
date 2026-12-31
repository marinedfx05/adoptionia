"""Tests des contrôles Pandera et de la zone des rejets (etl/schemas.py).
Aucun accès à S3 : l'écriture dans rejected/ est remplacée par une fausse fonction qui garde les fichiers en mémoire."""
import pandas as pd
import pytest
import etl.schemas as schemas
from etl.schemas import raw_schema, clean_schema, classified_schema, validate_or_reject

GOOD_TEXT = "My manager forced the whole team to use Copilot without any training."


@pytest.fixture
def written(monkeypatch):
    """Remplace save_parquet : on note ce qui aurait été envoyé dans S3."""
    files = {}
    monkeypatch.setattr(schemas, "save_parquet", lambda df, key: files.__setitem__(key, df))
    return files


def raw_rows(*texts):
    return pd.DataFrame({"objectID": [str(i) for i in range(len(texts))], "comment_text": list(texts),
                         "created_at": ["2026-11-20T10:00:00Z"] * len(texts)})


def clean_rows(n=3):
    return pd.DataFrame({"verbatim_id": [f"hn_{i}" for i in range(n)], "source": "hn", "text": GOOD_TEXT,
                         "lang": "en", "created_on": pd.to_datetime(["2026-11-20"] * n, utc=True),
                         "batch_id": "2026-11-20", "transform_version": "v1",
                         "author_id": "0123456789abcdef"})


def test_valid_rows_pass_and_nothing_is_rejected(written):
    out = validate_or_reject(raw_rows("a", "b"), raw_schema, "raw")
    assert len(out) == 2
    assert written == {}                                         # rien dans rejected/


def test_comment_without_text_goes_to_rejected(written):
    """Le cas du J9 : un commentaire sans texte est mis de côté, les autres continuent."""
    out = validate_or_reject(raw_rows("a", None, "c"), raw_schema, "raw")
    assert len(out) == 2
    (key, rejected), = written.items()
    assert key.startswith("rejected/raw_") and key.endswith(".parquet")
    assert rejected["objectID"].tolist() == ["1"]
    assert "comment_text : not_nullable" in rejected["reject_reason"].iloc[0]
    assert rejected["reject_layer"].iloc[0] == "raw"


def test_clean_rules_short_text_email_language(written):
    df = clean_rows(4)
    df.loc[0, "text"] = "too short"
    df.loc[1, "text"] = GOOD_TEXT + " write to joe@acme.com"
    df.loc[2, "lang"] = "de"
    out = validate_or_reject(df, clean_schema, "clean")
    assert out["verbatim_id"].tolist() == ["hn_3"]               # seule la ligne saine reste
    rejected = next(iter(written.values()))
    reasons = dict(zip(rejected["verbatim_id"], rejected["reject_reason"]))
    assert "str_length" in reasons["hn_0"]
    assert "e-mail non anonymisé" in reasons["hn_1"]
    assert "isin" in reasons["hn_2"]


def test_llm_error_is_rejected_and_will_be_retried(written):
    df = pd.DataFrame({"verbatim_id": ["hn_1", "hn_2"], "adkar_stage": ["Desire", "error"]})
    out = validate_or_reject(df, classified_schema, "classified")
    assert out["verbatim_id"].tolist() == ["hn_1"]               # "error" n'est pas enregistré comme classé
    assert len(written) == 1


def test_all_rows_rejected_returns_empty_table(written):
    out = validate_or_reject(raw_rows(None, None), raw_schema, "raw")
    assert out.empty and len(written) == 1


def test_unreadable_date_is_rejected(written):
    df = clean_rows(2).astype({"created_on": object})
    df.loc[1, "created_on"] = "pas une date"
    out = validate_or_reject(df, clean_schema, "clean")
    assert out["verbatim_id"].tolist() == ["hn_0"]
    assert "created_on" in next(iter(written.values()))["reject_reason"].iloc[0]


# --- Le nettoyage complet (etl/run_clean.py) : contrôles + seuil d'alerte de 20 % ---

WORK_TEXTS = [f"At work my manager asked the team to adopt the new AI assistant, week {i} was hard." for i in range(5)]


@pytest.fixture
def fake_pipeline(monkeypatch, written):
    """Remplace S3 (lecture du brut) et Discord (alerte) par des faux ; renvoie la liste des alertes envoyées."""
    monkeypatch.setenv("S3_BUCKET", "bucket-de-test")
    import etl.extract, monitoring.alerts
    alerts = []
    monkeypatch.setattr(monitoring.alerts, "alert", alerts.append)

    def use_raw(texts):
        raw = pd.DataFrame({"objectID": [str(i) for i in range(len(texts))], "comment_text": texts,
                            "author": "bob", "story_title": "Ask HN: AI at work",
                            "created_at": "2026-11-20T10:00:00Z", "_ingested_at": 1763600000})
        monkeypatch.setattr(etl.extract, "load_raw_hn", lambda: raw)
    return use_raw, alerts


def test_clean_with_checks_counts_rejects_without_alert(fake_pipeline):
    use_raw, alerts = fake_pipeline
    use_raw(WORK_TEXTS[:4] + [None])                             # 1 cassé sur 5 = 20 % : pas d'alerte
    from etl.run_clean import clean_with_checks
    clean, stats = clean_with_checks()
    assert (stats["bruts_lus"], stats["rejetes_brut"], stats["verbatims_propres"]) == (5, 1, 4)
    assert len(clean) == 4 and alerts == []


def test_clean_with_checks_alerts_above_20_percent(fake_pipeline):
    use_raw, alerts = fake_pipeline
    use_raw(WORK_TEXTS[:3] + [None, None])                       # 2 cassés sur 5 = 40 % : alerte Discord
    from etl.run_clean import clean_with_checks
    clean_with_checks()
    assert len(alerts) == 1 and "40%" in alerts[0]


def test_missing_column_stops_with_clear_message(written):
    """Une colonne absente = fichier mal formé : on s'arrête (l'alerte ETL part) au lieu de tout rejeter en silence."""
    with pytest.raises(ValueError, match="structure invalide.*comment_text"):
        validate_or_reject(raw_rows("a").drop(columns="comment_text"), raw_schema, "raw")
    assert written == {}


def test_clean_row_without_batch_or_version_is_rejected(written):
    """J04 : une ligne propre sans lot, ou avec une version mal écrite, part dans rejected/."""
    df = clean_rows(3)
    df.loc[0, "batch_id"] = None
    df.loc[1, "transform_version"] = "version1"
    out = validate_or_reject(df, clean_schema, "clean")
    assert out["verbatim_id"].tolist() == ["hn_2"]
    reasons = " ".join(next(iter(written.values()))["reject_reason"])
    assert "batch_id" in reasons and "transform_version" in reasons


def test_clean_row_with_unhashed_author_is_rejected(written):
    """J05 : un pseudo en clair ou un ancien code de 8 caractères ne passe pas le contrôle de Silver."""
    df = clean_rows(3)
    df.loc[0, "author_id"] = "bob42"
    df.loc[1, "author_id"] = "a91f3c2e"
    out = validate_or_reject(df, clean_schema, "clean")
    assert out["verbatim_id"].tolist() == ["hn_2"]
    assert "author_id" in next(iter(written.values()))["reject_reason"].iloc[0]
