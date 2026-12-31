"""Tests des corrections de l'audit, sans appel à S3 ni au LLM (remplacés par de faux objets).
Lancer depuis la racine du projet : pytest -v"""
import os
os.environ.setdefault("LLM_API_KEY", "cle-de-test")    # rag.llm exige une clé à l'import (jamais utilisée ici)
os.environ.setdefault("S3_BUCKET", "bucket-de-test")

import runpy
import pandas as pd
import pytest
import api.main
import etl.load
import rag.classify
import rag.llm
import rag.plan
import rag.store


def fake_s3(error):
    """Imite pd.read_parquet : le fichier propre est lisible, classified.parquet lève l'erreur donnée."""
    def read(path, *args, **kwargs):
        if path.endswith("classified.parquet"):
            raise error
        return pd.DataFrame({"verbatim_id": ["hn_1"], "source": ["hn"], "lang": ["en"],
                             "text": ["My team does not know how to use this tool at work"],
                             "created_on": pd.to_datetime(["2026-11-25"], utc=True)})
    return read


@pytest.fixture
def saved(monkeypatch):
    """Faux LLM et fausse écriture S3 : renvoie la liste des fichiers que le script aurait écrits."""
    written = []
    monkeypatch.setattr(etl.load, "save_parquet", lambda df, key: written.append((key, len(df))))
    monkeypatch.setattr(rag.classify, "classify", lambda text: {
        "adkar_stage": "Knowledge", "friction": True, "theme": "manque de formation",
        "sentiment": "negatif", "justification": "test", "prompt_version": "v2"})
    monkeypatch.setattr(rag.store, "get_collection",              # guide ADKAR déjà indexé
                        lambda name: type("C", (), {"count": lambda self: 5})())
    monkeypatch.setattr("time.sleep", lambda s: None)
    return written


def test_classify_stops_if_s3_fails(monkeypatch, saved):
    """Coupure S3 : le script s'arrête et n'écrase pas l'historique."""
    monkeypatch.setattr(pd, "read_parquet", fake_s3(ConnectionError("coupure S3")))
    with pytest.raises(ConnectionError):
        runpy.run_path("etl/run_classify.py", run_name="__main__")
    assert saved == []


def test_classify_first_run(monkeypatch, saved):
    """Fichier absent : c'est un vrai premier lancement, tout est classé."""
    monkeypatch.setattr(pd, "read_parquet", fake_s3(FileNotFoundError()))
    runpy.run_path("etl/run_classify.py", run_name="__main__")
    assert ("clean/classified.parquet", 1) in saved


def test_index_stops_if_s3_fails(monkeypatch):
    """Coupure S3 : la base vectorielle n'est pas réindexée sans les étapes ADKAR."""
    def forbidden(name):
        pytest.fail("la base vectorielle ne doit pas être touchée")
    monkeypatch.setattr(rag.store, "get_collection", forbidden)
    monkeypatch.setattr(pd, "read_parquet", fake_s3(ConnectionError("coupure S3")))
    with pytest.raises(ConnectionError):
        runpy.run_path("rag/index.py", run_name="__main__")


def test_analyze_anonymizes_before_llm(monkeypatch):
    """L'e-mail et le lien saisis dans l'interface ne partent jamais vers le LLM."""
    received = []
    monkeypatch.setattr(api.main, "classify", lambda text: received.append(text) or {"adkar_stage": "none"})
    monkeypatch.setattr(api.main, "log_event", lambda **kwargs: None)
    api.main.analyze(api.main.VerbatimIn(text="Write to bob@acme.com or see https://acme.com/x"))
    assert received == ["Write to [EMAIL] or see [URL]"]


def test_plan_calls_llm_three_times_at_most(monkeypatch):
    """LLM en panne : 3 essais pour un plan, pas 9."""
    calls = []
    def broken(**kwargs):
        calls.append(1)
        raise ConnectionError("LLM en panne")
    monkeypatch.setattr(rag.llm.client.chat.completions, "create", broken)
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(rag.plan, "embed", lambda texts: [[0.0]])
    monkeypatch.setattr(rag.plan, "find_verbatims", lambda q, s: ([{"verbatim_id": "hn_1"}], ["texte"]))
    monkeypatch.setattr(rag.plan, "get_collection",
                        lambda name: type("C", (), {"query": lambda self, **k: {"documents": [["guide"]]}})())
    with pytest.raises(ConnectionError):
        rag.plan.make_plan("Knowledge")
    assert len(calls) == 3
