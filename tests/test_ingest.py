"""Tests de la collecte (J02, J03) : chaque commentaire brut porte son lot (batch_id) et sa tentative (run_id),
et chaque lancement écrit un manifeste dont les comptes se rapprochent.
Sans appel à S3 ni à l'API Hacker News (faux objets). Lancer depuis la racine du projet : pytest -v"""
import os
os.environ.setdefault("S3_BUCKET", "bucket-de-test")   # etl.ingest exige un bucket à l'import (jamais contacté ici)

import json
import uuid
import pytest
from botocore.exceptions import ClientError
import etl.ingest as ingest


class FakeS3:
    """Imite S3 en mémoire : put_object / get_object, avec la même erreur que S3 si le fichier n'existe pas."""
    def __init__(self, fail_on=()):
        self.files, self.fail_on = {}, set(fail_on)

    def put_object(self, Bucket, Key, Body):
        if Key in self.fail_on:
            raise ConnectionError("coupure réseau simulée")
        self.files[Key] = Body

    def get_object(self, Bucket, Key):
        if Key not in self.files:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        body = self.files[Key]
        return {"Body": type("B", (), {"read": lambda self: body})()}


@pytest.fixture
def fake(monkeypatch):
    """Collecte simulée : 2 mots-clés, le commentaire 2 sort sur les deux, le 3 est déjà dans S3."""
    s3 = FakeS3()
    results = {"q1": [{"objectID": "1"}, {"objectID": "2"}], "q2": [{"objectID": "2"}, {"objectID": "3"}]}
    monkeypatch.setattr(ingest, "s3", s3)
    monkeypatch.setattr(ingest, "QUERIES", ["q1", "q2"])
    monkeypatch.setattr(ingest, "fetch", lambda q, since: [dict(h) for h in results[q]])
    monkeypatch.setattr(ingest, "already_in_s3", lambda key: key == "raw/hn/3.json" or key in s3.files)
    monkeypatch.setattr(ingest.time, "sleep", lambda s: None)
    monkeypatch.setenv("RUN_ID", "run-test")
    return s3


def manifest_of(s3, run):
    key = [k for k in s3.files if k.startswith("raw/batches/")][0]
    return key, json.loads(s3.files[key])


# --- J02 : batch_id et run_id ---

def test_stamp_ajoute_lot_et_tentative():
    hit = ingest.stamp({"objectID": "1"}, '"my job" AI', "run-test", 1797897600)  # 2026-12-22 00:00:00 UTC
    assert hit["batch_id"] == "2026-12-22"
    assert hit["run_id"] == "run-test"
    assert hit["_query"] == '"my job" AI'
    assert hit["_ingested_at"] == 1797897600


def test_batch_id_en_utc():
    # 23 h 59 UTC le 21/12 : déjà le 22 à Paris, mais le lot reste celui du 21 (date UTC)
    assert ingest.to_batch_id(1797897599) == "2026-12-21"


def test_run_id_fourni_par_le_runner(monkeypatch):
    monkeypatch.setenv("RUN_ID", "fourni-par-le-runner")
    assert ingest.get_run_id() == "fourni-par-le-runner"


def test_run_id_cree_si_script_lance_seul(monkeypatch):
    monkeypatch.delenv("RUN_ID", raising=False)
    run_id = ingest.get_run_id()
    assert uuid.UUID(run_id).version == 4
    assert run_id != ingest.get_run_id()               # une nouvelle tentative = un nouvel identifiant


def test_fichier_ecrit_dans_bronze_contient_lot_et_tentative(fake):
    run = ingest.ingest(days=2)
    hit = json.loads(fake.files["raw/hn/1.json"])
    assert hit["run_id"] == "run-test"
    key, _ = manifest_of(fake, run)
    assert hit["batch_id"] == key.split("/")[-1].removesuffix(".json")   # même lot que le manifeste


# --- J03 : manifeste et rapprochement des comptes ---

def test_comptes_par_identifiant_unique(fake):
    run = ingest.ingest(days=2)
    # 4 résultats d'API, mais 3 identifiants uniques (le 2 sort sur les deux mots-clés)
    assert run["per_query"] == {"q1": 2, "q2": 2}
    assert run["counts"] == {"received": 3, "already_present": 1, "written": 2, "errors": 0}
    assert run["reconciled"] is True
    assert sorted(run["written_ids"]) == ["1", "2"]
    assert json.loads(fake.files["raw/hn/2.json"])["_query"] == "q1"   # le premier mot-clé qui l'a trouvé


def test_manifeste_ecrit_dans_raw_batches(fake):
    run = ingest.ingest(days=2)
    key, manifest = manifest_of(fake, run)
    assert key == f"raw/batches/{manifest['batch_id']}.json"
    assert manifest["runs"][0]["run_id"] == "run-test"
    assert manifest["runs"][0]["max_per_query"] == 2 and manifest["runs"][0]["api_cap"] == 1000


def test_deuxieme_lancement_ajoute_sans_ecraser(fake, monkeypatch):
    ingest.ingest(days=2)
    monkeypatch.setenv("RUN_ID", "run-test-2")
    ingest.ingest(days=2)
    _, manifest = manifest_of(fake, None)
    assert [r["run_id"] for r in manifest["runs"]] == ["run-test", "run-test-2"]
    assert manifest["runs"][1]["counts"]["written"] == 0              # idempotent : rien de réécrit
    assert manifest["runs"][1]["counts"]["already_present"] == 3


def test_erreur_d_ecriture_comptee_puis_echec_visible(fake):
    fake.fail_on.add("raw/hn/1.json")
    with pytest.raises(RuntimeError, match="non écrits"):
        ingest.ingest(days=2)
    _, manifest = manifest_of(fake, None)                             # le manifeste est écrit malgré l'erreur
    run = manifest["runs"][0]
    assert run["counts"] == {"received": 3, "already_present": 1, "written": 1, "errors": 1}
    assert run["reconciled"] is True and run["error_ids"] == ["1"]


def test_rapprochement_detecte_une_perte():
    assert ingest.reconcile({"received": 5, "already_present": 2, "written": 3, "errors": 0})
    assert not ingest.reconcile({"received": 5, "already_present": 2, "written": 2, "errors": 0})
