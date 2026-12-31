"""Tests de la zone Gold (J06), sans accès à S3 (lectures et écritures remplacées par des faux).
Lancer depuis la racine du projet : pytest -v"""
import os
os.environ.setdefault("S3_BUCKET", "bucket-de-test")

import pandas as pd
import pytest
import etl.gold as gold
import etl.load
import etl.schemas as schemas
from etl.schemas import gold_schema, validate_or_reject

TEXT = "My manager forced the whole team to use Copilot without any training."


def silver(n=3):
    return pd.DataFrame({
        "verbatim_id": [f"hn_{i}" for i in range(n)], "source": "hn", "text": TEXT, "context": "AI at work",
        "author_id": "0123456789abcdef", "created_on": pd.to_datetime(["2026-12-20"] * n, utc=True),
        "ingested_on": pd.to_datetime(["2026-12-22"] * n, utc=True), "lang": "en",
        "batch_id": "2026-12-22", "transform_version": "v1"})


def classified():
    # hn_0 classé ; hn_1 classé, avec des colonnes en plus (comme le vrai fichier) ; hn_2 jamais classé
    return pd.DataFrame({"verbatim_id": ["hn_0", "hn_1"], "adkar_stage": ["Desire", "none"],
                         "friction": [True, False], "batch_id": ["2026-12-01", None]})


def test_left_join_keeps_every_silver_row():
    out = gold.build_gold(silver(), classified())
    assert out["verbatim_id"].tolist() == ["hn_0", "hn_1", "hn_2"]
    assert out["adkar_stage"].tolist() == ["Desire", "none", None]       # pas encore classé : vide


def test_exactly_the_contract_columns():
    out = gold.build_gold(silver(), classified())
    assert list(out.columns) == ["verbatim_id", "batch_id", "transform_version", "text", "lang",
                                 "created_on", "adkar_stage"]
    assert out["batch_id"].tolist() == ["2026-12-22"] * 3                 # le lot vient de Silver, pas des classements


def test_one_stage_per_text_even_if_classified_twice():
    twice = pd.concat([classified(), pd.DataFrame({"verbatim_id": ["hn_0"], "adkar_stage": ["Ability"]})])
    out = gold.build_gold(silver(), twice)
    assert len(out) == 3
    assert out.loc[out["verbatim_id"] == "hn_0", "adkar_stage"].item() == "Ability"   # le plus récent


def test_never_classified_gives_gold_without_stage():
    out = gold.build_gold(silver(), pd.DataFrame(columns=["verbatim_id", "adkar_stage"]))
    assert len(out) == 3 and out["adkar_stage"].isna().all()


@pytest.fixture
def written(monkeypatch):
    files = {}
    monkeypatch.setattr(schemas, "save_parquet", lambda df, key: files.__setitem__(key, df))
    return files


def test_gold_schema_accepts_gold():
    gold_schema.validate(gold.build_gold(silver(), classified()))


def test_gold_schema_rejects_unknown_stage(written):
    df = gold.build_gold(silver(), classified())
    df.loc[0, "adkar_stage"] = "error"
    out = validate_or_reject(df, gold_schema, "gold")
    assert out["verbatim_id"].tolist() == ["hn_1", "hn_2"]
    (key, rejected), = written.items()
    assert key.startswith("rejected/gold_") and "adkar_stage" in rejected["reject_reason"].iloc[0]


def test_gold_schema_refuses_a_column_outside_the_contract(written):
    df = gold.build_gold(silver(), classified()).assign(author_id="0123456789abcdef")
    with pytest.raises(ValueError, match="structure invalide"):
        validate_or_reject(df, gold_schema, "gold")


def test_main_reads_silver_and_classified_and_writes_gold(monkeypatch, written):
    def fake_read(path, *args, **kwargs):
        return silver() if path.endswith("verbatims.parquet") else classified()
    saved = {}
    monkeypatch.setattr(gold.pd, "read_parquet", fake_read)
    monkeypatch.setattr(etl.load, "save_parquet", lambda df, key: saved.__setitem__(key, df))
    counts = gold.main({"batch_id": "2026-12-22", "run_id": "run-test"})
    assert counts == {"rows_in": 3, "rows_out": 3}
    assert list(saved) == ["gold/verbatims_gold.parquet"]
    assert written == {}                                                   # rien rejeté


def test_main_stops_if_classified_is_unreadable(monkeypatch):
    def fake_read(path, *args, **kwargs):
        if path.endswith("classified.parquet"):
            raise PermissionError("droits S3")
        return silver()
    monkeypatch.setattr(gold.pd, "read_parquet", fake_read)
    monkeypatch.setattr(etl.load, "save_parquet", lambda df, key: pytest.fail("rien ne doit être écrit"))
    with pytest.raises(PermissionError):
        gold.main()
