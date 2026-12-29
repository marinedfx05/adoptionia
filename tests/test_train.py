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
