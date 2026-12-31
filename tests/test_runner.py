"""Tests du runner (J07, J08) : ordre des étapes, arrêt sur erreur, étapes sautées, reprise.
Les étapes sont de faux modules : ni S3, ni LLM, ni Discord. Lancer depuis la racine du projet : pytest -v"""
import os
os.environ.setdefault("S3_BUCKET", "bucket-de-test")    # exigé à l'import par les vraies étapes (jamais contacté ici)

import sys
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pandas as pd
import pytest
import pipeline.runner as runner

ORDER = ["ingest", "clean", "classify", "gold", "score", "load_sql", "index"]


@pytest.fixture
def fake(monkeypatch):
    """Remplace chaque étape par un faux module qui note son passage. fake.fail["gold"] = erreur : gold échoue."""
    f = SimpleNamespace(calls=[], contexts=[], alerts=[], fail={}, returns={})

    def make_main(name):
        def main(ctx):
            f.calls.append(name)
            f.contexts.append((dict(ctx), os.environ.get("RUN_ID")))
            if name in f.fail:
                raise f.fail[name]
            return f.returns.get(name, {"rows_in": 10, "rows_out": 9})
        return main

    steps = []
    for step in runner.STEPS:
        monkeypatch.setitem(sys.modules, f"fausse_etape_{step.name}", SimpleNamespace(main=make_main(step.name)))
        steps.append(step._replace(module=f"fausse_etape_{step.name}"))
    monkeypatch.setattr(runner, "STEPS", steps)
    monkeypatch.setattr(runner, "alert", f.alerts.append)
    monkeypatch.setattr(runner, "load_dotenv", lambda: None)       # le vrai .env n'est jamais lu par les tests
    monkeypatch.setenv("LLM_API_KEY", "cle-de-test")
    monkeypatch.setenv("RUN_ID", "ancienne-tentative")              # remis en place par pytest après chaque test
    return f


def statuses(capsys) -> dict:
    """Relit le bilan affiché : {étape: statut}."""
    lines = capsys.readouterr().out.split("Bilan")[-1].splitlines()
    return {line.split()[0]: line.split()[1] for line in lines if line.strip() and line.split()[0] in ORDER}


# --- Ordre et identifiants ---

def test_steps_are_the_contract_dag():
    assert [s.name for s in runner.STEPS] == ORDER
    assert [s.name for s in runner.STEPS if s.needs_llm] == ["classify", "index"]


def test_all_steps_run_in_order(fake, capsys):
    assert runner.main([]) == 0
    assert fake.calls == ORDER
    assert statuses(capsys) == dict.fromkeys(ORDER, "OK")
    assert fake.alerts == []


def test_every_step_gets_the_same_identifiers(fake):
    runner.main([])
    ctx, env_run_id = fake.contexts[0]
    assert ctx == {"batch_id": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "run_id": env_run_id}
    assert uuid.UUID(env_run_id).version == 4
    assert all(c == (ctx, env_run_id) for c in fake.contexts)


def test_each_launch_is_a_new_attempt(fake):
    runner.main([])
    runner.main([])
    assert len({ctx["run_id"] for ctx, _ in fake.contexts}) == 2


# --- Échec d'une étape (indicateur 3.2) ---

def test_failure_skips_next_steps_alerts_and_exits_in_error(fake, capsys):
    fake.fail["gold"] = ValueError("texte d'un commentaire")
    assert runner.main([]) == 1
    assert fake.calls == ["ingest", "clean", "classify", "gold"]    # rien ne tourne après l'échec
    assert statuses(capsys) == {"ingest": "OK", "clean": "OK", "classify": "OK", "gold": "FAILED",
                                "score": "SKIPPED", "load_sql": "SKIPPED", "index": "SKIPPED"}
    (message,) = fake.alerts                                        # une seule alerte
    assert "gold" in message and "ValueError" in message
    assert fake.contexts[0][0]["run_id"] in message
    assert "commentaire" not in message                             # le détail reste dans le journal du serveur


def test_failure_detail_is_in_the_journal(fake, capsys):
    fake.fail["clean"] = ValueError("colonne absente")
    runner.main([])
    assert "ValueError: colonne absente" in capsys.readouterr().out


def test_systemexit_in_a_step_is_a_failure(fake):
    """run_clean s'arrête par SystemExit si le .env est incomplet : l'alerte doit partir quand même."""
    fake.fail["clean"] = SystemExit("HASH_SALT manque dans le .env")
    assert runner.main([]) == 1
    assert fake.calls == ["ingest", "clean"] and len(fake.alerts) == 1


def test_step_that_cannot_be_imported_is_a_failure(fake, monkeypatch):
    monkeypatch.setattr(runner, "STEPS", [s._replace(module="module_absent") if s.name == "gold" else s
                                          for s in runner.STEPS])
    assert runner.main([]) == 1
    assert "score" not in fake.calls and len(fake.alerts) == 1


# --- Étapes sautées sans erreur ---

@pytest.mark.parametrize("key", [None, ""])
def test_without_llm_key_only_llm_steps_are_skipped(fake, monkeypatch, capsys, key):
    monkeypatch.delenv("LLM_API_KEY") if key is None else monkeypatch.setenv("LLM_API_KEY", key)
    assert runner.main([]) == 0
    assert fake.calls == ["ingest", "clean", "gold", "score", "load_sql"]
    found = statuses(capsys)
    assert found["classify"] == found["index"] == "SKIPPED"
    assert fake.alerts == []


def test_step_not_written_yet_is_skipped(fake, monkeypatch, capsys):
    monkeypatch.setattr(runner, "STEPS", [s._replace(module=None) if s.name in ("score", "load_sql") else s
                                          for s in runner.STEPS])
    assert runner.main([]) == 0
    assert fake.calls == ["ingest", "clean", "classify", "gold", "index"]
    assert statuses(capsys)["score"] == "SKIPPED"


def test_step_without_counts_is_ok(fake, capsys):
    fake.returns["score"] = None
    assert runner.main([]) == 0
    assert statuses(capsys)["score"] == "OK"


# --- Reprise ---

def test_from_starts_at_the_given_step(fake, capsys):
    assert runner.main(["--from", "gold", "--batch-id", "2026-12-18"]) == 0
    assert fake.calls == ["gold", "score", "load_sql", "index"]
    assert {ctx["batch_id"] for ctx, _ in fake.contexts} == {"2026-12-18"}
    assert statuses(capsys)["ingest"] == "SKIPPED"


def test_old_batch_cannot_be_collected_again(fake):
    """Bronze ne ment jamais : ce qui est collecté aujourd'hui porte la date d'aujourd'hui."""
    with pytest.raises(SystemExit) as stop:
        runner.main(["--batch-id", "2026-12-18"])
    assert stop.value.code == 2 and fake.calls == []


@pytest.mark.parametrize("args", [["--from", "inconnue"], ["--from", "gold", "--batch-id", "18/12/2026"]])
def test_wrong_options_stop_before_any_step(fake, args):
    with pytest.raises(SystemExit) as stop:
        runner.main(args)
    assert stop.value.code == 2 and fake.calls == []


# --- Les vraies étapes respectent main(ctx) -> {"rows_in", "rows_out"} ---

CTX = {"batch_id": "2026-12-22", "run_id": "run-test"}


def test_real_steps_expose_main(monkeypatch):
    import importlib
    monkeypatch.setenv("LLM_API_KEY", "cle-de-test")
    for step in runner.STEPS:
        if step.module:
            assert callable(importlib.import_module(step.module).main), step.name


def test_ingest_main_counts(monkeypatch):
    import etl.ingest
    days = []
    monkeypatch.setattr(etl.ingest, "ingest", lambda d: days.append(d) or {"counts": {"received": 26, "written": 6}})
    assert etl.ingest.main(CTX) == {"rows_in": 26, "rows_out": 6}
    assert days == [2]


def test_clean_main_counts(monkeypatch):
    import etl.load, etl.run_clean
    monkeypatch.setenv("HASH_SALT", "sel-de-test")
    monkeypatch.setattr(etl.run_clean, "load_dotenv", lambda: None)
    monkeypatch.setattr(etl.run_clean, "clean_with_checks",
                        lambda: (pd.DataFrame({"verbatim_id": ["hn_1", "hn_2"]}), {"bruts_lus": 5}))
    monkeypatch.setattr(etl.load, "save_parquet", lambda df, key: None)
    assert etl.run_clean.main(CTX) == {"rows_in": 5, "rows_out": 2}


def test_classify_main_counts_only_new_texts(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "cle-de-test")
    import etl.run_classify as rc
    clean = pd.DataFrame({"verbatim_id": ["hn_1", "hn_2", "hn_3"], "text": "My team does not know how to use AI"})
    old = pd.DataFrame({"verbatim_id": ["hn_1"], "adkar_stage": ["none"], "friction": [False]})
    monkeypatch.setattr(rc.pd, "read_parquet", lambda path: old if path.endswith("classified.parquet") else clean)
    monkeypatch.setattr(rc, "get_collection", lambda name: SimpleNamespace(count=lambda: 5))
    monkeypatch.setattr(rc, "classify", lambda text: {"adkar_stage": "Desire", "friction": True})
    monkeypatch.setattr(rc, "validate_or_reject", lambda df, schema, layer: df.head(1))     # 1 réponse sur 2 rejetée
    monkeypatch.setattr(rc, "save_parquet", lambda df, key: None)
    monkeypatch.setattr(rc.time, "sleep", lambda s: None)
    assert rc.main(CTX) == {"rows_in": 2, "rows_out": 1}


def test_index_main_counts(monkeypatch):
    import rag.index
    monkeypatch.setattr(rag.index.pd, "read_parquet", lambda path: pd.DataFrame({"verbatim_id": ["hn_1", "hn_2"]}))
    monkeypatch.setattr(rag.index, "index_verbatims", lambda df: 5)
    monkeypatch.setattr(rag.index, "index_knowledge", lambda: 5)
    assert rag.index.main(CTX) == {"rows_in": 2, "rows_out": 5}
