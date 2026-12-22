"""Tests de la collecte (J02) : chaque commentaire brut porte son lot (batch_id) et sa tentative (run_id).
Sans appel à S3 ni à l'API Hacker News. Lancer depuis la racine du projet : pytest -v"""
import os
os.environ.setdefault("S3_BUCKET", "bucket-de-test")   # etl.ingest exige un bucket à l'import (jamais contacté ici)

import json
import uuid
import etl.ingest as ingest


def test_stamp_ajoute_lot_et_tentative():
    hit = ingest.stamp({"objectID": "1"}, '"my job" AI', "run-test", 1797897600)  # 2026-12-22 00:00:00 UTC
    assert hit["batch_id"] == "2026-12-22"
    assert hit["run_id"] == "run-test"
    assert hit["_query"] == '"my job" AI'
    assert hit["_ingested_at"] == 1797897600


def test_batch_id_en_utc():
    # 23 h 59 UTC le 21/12 : déjà le 22 à Paris, mais le lot reste celui du 21 (date UTC)
    hit = ingest.stamp({}, "q", "r", 1797897599)
    assert hit["batch_id"] == "2026-12-21"


def test_run_id_fourni_par_le_runner(monkeypatch):
    monkeypatch.setenv("RUN_ID", "fourni-par-le-runner")
    assert ingest.get_run_id() == "fourni-par-le-runner"


def test_run_id_cree_si_script_lance_seul(monkeypatch):
    monkeypatch.delenv("RUN_ID", raising=False)
    run_id = ingest.get_run_id()
    assert uuid.UUID(run_id).version == 4
    assert run_id != ingest.get_run_id()               # une nouvelle tentative = un nouvel identifiant


def test_fichier_ecrit_dans_bronze_contient_lot_et_tentative(monkeypatch):
    """Simule une collecte complète : le JSON déposé dans raw/hn/ contient batch_id et run_id."""
    written = {}

    class FakeS3:
        def put_object(self, Bucket, Key, Body):
            written[Key] = Body

    monkeypatch.setattr(ingest, "s3", FakeS3())
    monkeypatch.setattr(ingest, "already_in_s3", lambda key: False)
    monkeypatch.setattr(ingest, "fetch", lambda q, since: [{"objectID": "42", "comment_text": "texte"}])
    monkeypatch.setattr(ingest, "QUERIES", ["q"])
    monkeypatch.setattr(ingest.time, "sleep", lambda s: None)
    monkeypatch.setenv("RUN_ID", "run-test")

    ingest.ingest(days=2)

    hit = json.loads(written["raw/hn/42.json"])
    assert hit["run_id"] == "run-test"
    assert len(hit["batch_id"]) == 10 and hit["batch_id"][4] == "-"
