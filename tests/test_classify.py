"""Tests de la classification nocturne (etl/run_classify.py) : ne jamais perdre un classement déjà payé,
ne jamais cacher une panne du LLM. Sans S3, LLM ni ChromaDB (faux objets). Lancer : pytest -v"""
import os
os.environ.setdefault("LLM_API_KEY", "cle-de-test")    # rag.llm exige une clé à l'import (jamais utilisée ici)
os.environ.setdefault("S3_BUCKET", "bucket-de-test")

from types import SimpleNamespace
import pandas as pd
import pytest
import etl.run_classify as rc
import etl.schemas

GOOD = {"adkar_stage": "Desire", "friction": True, "theme": "peur du changement",
        "sentiment": "negatif", "justification": "test", "prompt_version": "v2"}
ERROR = {"adkar_stage": "error", "friction": None, "theme": None, "sentiment": None, "justification": None}


@pytest.fixture
def night(monkeypatch):
    """Une nuit simulée : hn_0 déjà classé, hn_1 à hn_3 nouveaux. night.answers = réponses du LLM, dans l'ordre."""
    n = SimpleNamespace(answers=[], saved={}, guide_sections=5, guide_indexed=0)
    clean = pd.DataFrame({"verbatim_id": [f"hn_{i}" for i in range(4)],
                          "text": "My team does not know how to use this tool at work"})
    old = pd.DataFrame({"verbatim_id": ["hn_0"], **{k: [v] for k, v in GOOD.items()}})

    def answer(text):
        out = n.answers.pop(0)
        if isinstance(out, Exception):
            raise out
        return dict(out)

    def index_guide():
        n.guide_indexed += 1
        return 5

    monkeypatch.setattr(rc.pd, "read_parquet", lambda path: old if path.endswith("classified.parquet") else clean)
    monkeypatch.setattr(rc, "classify", answer)
    monkeypatch.setattr(rc, "save_parquet", lambda df, key: n.saved.__setitem__(key, df))
    monkeypatch.setattr(etl.schemas, "save_parquet", lambda df, key: None)          # rejets : pas de S3
    monkeypatch.setattr(rc, "get_collection", lambda name: SimpleNamespace(count=lambda: n.guide_sections), raising=False)
    monkeypatch.setattr(rc, "index_knowledge", index_guide, raising=False)
    monkeypatch.setattr(rc.time, "sleep", lambda s: None)
    return n


def saved_ids(night):
    return night.saved["clean/classified.parquet"]["verbatim_id"].tolist()


def test_new_texts_are_added_to_the_history(night):
    night.answers = [GOOD, GOOD, GOOD]
    assert rc.main() == {"rows_in": 3, "rows_out": 3}
    assert saved_ids(night) == ["hn_0", "hn_1", "hn_2", "hn_3"]


def test_outage_in_the_middle_keeps_what_is_already_paid(night):
    night.answers = [GOOD, GOOD, ConnectionError("API en panne")]
    with pytest.raises(ConnectionError):                     # l'étape échoue bien : le runner alerte
        rc.main()
    assert saved_ids(night) == ["hn_0", "hn_1", "hn_2"]


def test_llm_that_never_answers_is_a_failure(night):
    night.answers = [ERROR, ERROR, ERROR]
    with pytest.raises(RuntimeError, match="aucune réponse valide"):
        rc.main()
    assert night.saved == {}


def test_some_invalid_answers_are_not_a_failure(night):
    night.answers = [GOOD, ERROR, GOOD]
    assert rc.main() == {"rows_in": 3, "rows_out": 2}
    assert "hn_2" not in saved_ids(night)                    # réessayé la nuit suivante


def test_badly_typed_answer_does_not_lose_the_night(night, tmp_path):
    """Le LLM écrit parfois "true" (texte) au lieu de true, ou une liste de thèmes au lieu d'un texte."""
    night.answers = [GOOD, {**GOOD, "friction": "true", "theme": ["peur", "temps"]}, {**GOOD, "friction": "peut-être"}]
    assert rc.main()["rows_out"] == 3
    df = night.saved["clean/classified.parquet"].set_index("verbatim_id")
    assert df["friction"].tolist()[:3] == [True, True, True] and pd.isna(df.loc["hn_3", "friction"])
    df.to_parquet(tmp_path / "ok.parquet")                   # le fichier s'écrit vraiment


def test_nothing_new_writes_nothing(night, monkeypatch):
    monkeypatch.setattr(rc, "LIMIT", 0)
    assert rc.main() == {"rows_in": 0, "rows_out": 0}
    assert night.saved == {}


@pytest.mark.parametrize("sections, expected", [(0, 1), (5, 0)])
def test_guide_is_indexed_before_the_first_classification(night, sections, expected):
    """Serveur neuf : sans le guide ADKAR dans ChromaDB, le LLM classait sans aucun repère, en silence."""
    night.guide_sections, night.answers = sections, [GOOD, GOOD, GOOD]
    rc.main()
    assert night.guide_indexed == expected


# --- Traçabilité : quel LLM a produit chaque classement ---

def test_each_new_classification_keeps_the_llm_name(night):
    night.answers = [{**GOOD, "llm_model": "mistral-small-latest"}] * 3
    rc.main()
    df = night.saved["clean/classified.parquet"].set_index("verbatim_id")
    assert df.loc["hn_1", "llm_model"] == "mistral-small-latest"
    assert pd.isna(df.loc["hn_0", "llm_model"])              # classé avant cette colonne : inconnu, jamais inventé


@pytest.mark.parametrize("stage", ["Desire", "hors liste"])
def test_classify_says_which_llm_answered(monkeypatch, stage):
    import rag.classify
    monkeypatch.setattr(rag.classify, "adkar_context", lambda text: "guide")
    monkeypatch.setattr(rag.classify, "ask", lambda *a, **k: {"adkar_stage": stage, "llm_model": "inventé par le LLM"})
    monkeypatch.setattr(rag.classify, "MODEL", "modele-de-test", raising=False)
    assert rag.classify.classify("texte")["llm_model"] == "modele-de-test"
