"""Tests de ml/ : sans S3, avec de faux textes."""
import pandas as pd
import joblib

from ml.features import build_pipeline
from ml.train import prepare, train, save

STAGES = {"Desire": "want excited motivated", "Ability": "cannot use practice skill", "none": "kayak weather football"}


def fake_data(n=60):
    rows = []
    for i in range(n):
        stage = list(STAGES)[i % 3]
        rows.append({"verbatim_id": f"hn_{i}", "text": f"{STAGES[stage]} ai tool team {i}", "adkar_stage": stage})
    rows.append({"verbatim_id": "hn_rare", "text": "keep habit reward", "adkar_stage": "Reinforcement"})
    return pd.DataFrame(rows)


def test_prepare_retire_annotes_et_etapes_rares():
    df = prepare(fake_data(), annotated_ids={"hn_0", "hn_1"})
    assert not df["verbatim_id"].isin({"hn_0", "hn_1"}).any()
    assert "Reinforcement" not in set(df["adkar_stage"])          # 1 seul texte : retiré


def test_vocabulaire_appris_sur_le_train_seulement():
    pipe = build_pipeline().fit(["want excited motivated ai", "want excited ai", "cannot use skill ai", "cannot use ai"],
                                ["Desire", "Desire", "Ability", "Ability"])
    assert "football" not in pipe.named_steps["tfidf"].vocabulary_  # mot jamais vu au fit : pas de feature


def test_train_et_sauvegarde(tmp_path):
    model, scores = train(prepare(fake_data(), annotated_ids=set()))
    assert scores["n_test"] > 0 and 0 <= scores["f1_macro"] <= 1
    path = save(model, tmp_path / "models" / "model.joblib")
    assert joblib.load(path).predict(["want excited motivated"])[0] == "Desire"


# --- J04 : version, score sur les textes annotés, publication dans S3 ---
from ml.train import evaluate_annotated, make_model_version, publish


def test_model_version_date_et_commit():
    assert make_model_version("a1b2c3d4e5", ts=1798502400) == "2026-12-29-a1b2c3d"


def test_score_sur_textes_annotes():
    model, _ = train(prepare(fake_data(), annotated_ids=set()))
    annotated = pd.DataFrame({"text": ["want excited motivated", "kayak weather football"], "adkar_humain": ["Desire", "none"]})
    a = evaluate_annotated(model, annotated)
    assert a["annotated_accuracy"] == 1.0 and a["annotated_ref_accuracy"] == 0.5


class FakeS3:
    def __init__(self):
        self.calls = []
    def upload_file(self, filename, bucket, key):
        self.calls.append(("upload", key))
    def put_object(self, Bucket, Key, Body):
        self.calls.append(("put", Key, Body))


def test_publish_modele_avant_latest(tmp_path):
    s3 = FakeS3()
    key = publish(tmp_path / "model.joblib", "bucket", "2026-12-29-a1b2c3d", {"trained_at": "x"}, s3=s3)
    assert key == "models/2026-12-29-a1b2c3d/model.joblib"
    assert s3.calls[0] == ("upload", key)                       # le modèle d'abord
    assert s3.calls[1][1] == "models/latest.json" and '"model_version": "2026-12-29-a1b2c3d"' in s3.calls[1][2]
