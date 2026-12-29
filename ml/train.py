"""Entraîne le modèle ADKAR et l'enregistre dans models/model.joblib.

Lancement : python -m ml.train

1. Lit les textes (Silver) et les étapes données par le LLM (clean/classified.parquet), joints sur verbatim_id.
   C'est la règle du contrat tant que la zone Gold n'existe pas (docs/data-contract.md).
2. Retire les 90 textes annotés à la main (eval/test_set.csv) : ils servent seulement à l'évaluation finale.
3. Découpe en train et test (stratifié, random_state=42), entraîne le Pipeline sur le train seulement.
4. Affiche les scores face à « toujours l'étape la plus fréquente », puis enregistre le modèle.
"""
import os
from pathlib import Path

import joblib
import pandas as pd
from dotenv import load_dotenv
from sklearn.dummy import DummyClassifier
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.model_selection import train_test_split

from ml.features import RANDOM_STATE, build_pipeline

ROOT = Path(__file__).resolve().parents[1]
TEST_SET = ROOT / "eval" / "test_set.csv"
MODEL_PATH = ROOT / "models" / "model.joblib"


def load_labeled(bucket: str) -> pd.DataFrame:
    """Textes + étapes du LLM, un texte par verbatim_id."""
    clean = pd.read_parquet(f"s3://{bucket}/clean/verbatims.parquet")
    classified = pd.read_parquet(f"s3://{bucket}/clean/classified.parquet")
    df = clean[["verbatim_id", "text"]].merge(
        classified[["verbatim_id", "adkar_stage"]], on="verbatim_id", how="inner")
    return df.dropna(subset=["text", "adkar_stage"]).drop_duplicates("verbatim_id").reset_index(drop=True)


def prepare(df: pd.DataFrame, annotated_ids: set) -> pd.DataFrame:
    """Retire les textes annotés à la main et les étapes trop rares pour être réparties (moins de 2 textes)."""
    df = df[~df["verbatim_id"].isin(annotated_ids)]
    counts = df["adkar_stage"].value_counts()
    too_rare = counts[counts < 2].index.tolist()
    if too_rare:
        print("Étapes retirées (moins de 2 textes) :", too_rare)
    return df[~df["adkar_stage"].isin(too_rare)].reset_index(drop=True)


def train(df: pd.DataFrame):
    """Découpe, entraîne sur le train seulement, renvoie le modèle et ses scores sur le test."""
    X_train, X_test, y_train, y_test = train_test_split(
        df["text"], df["adkar_stage"], test_size=0.2, stratify=df["adkar_stage"], random_state=RANDOM_STATE)
    model = build_pipeline().fit(X_train, y_train)
    reference = DummyClassifier(strategy="most_frequent").fit(X_train, y_train)

    pred_mod, pred_ref = model.predict(X_test), reference.predict(X_test)
    scores = {
        "n_train": len(X_train), "n_test": len(X_test),
        "vocabulary": len(model.named_steps["tfidf"].vocabulary_),
        "accuracy": accuracy_score(y_test, pred_mod),
        "f1_macro": f1_score(y_test, pred_mod, average="macro", zero_division=0),
        "ref_accuracy": accuracy_score(y_test, pred_ref),
        "ref_f1_macro": f1_score(y_test, pred_ref, average="macro", zero_division=0),
        "report": classification_report(y_test, pred_mod, zero_division=0),
    }
    return model, scores


def save(model, path: Path = MODEL_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, path)
    return path


def main() -> None:
    load_dotenv()
    df = load_labeled(os.environ["S3_BUCKET"])
    annotated = set(pd.read_csv(TEST_SET)["verbatim_id"])
    df = prepare(df, annotated)
    print(f"{len(df)} textes utilisables (textes annotés à la main retirés)")

    model, s = train(df)
    print(f"{s['n_train']} textes pour entraîner, {s['n_test']} pour tester, vocabulaire de {s['vocabulary']} termes")
    print(f"Modèle                    : accuracy {s['accuracy']:.3f}, F1 macro {s['f1_macro']:.3f}")
    print(f"Toujours le plus fréquent : accuracy {s['ref_accuracy']:.3f}, F1 macro {s['ref_f1_macro']:.3f}")
    print(s["report"])
    print("Modèle enregistré :", save(model).relative_to(ROOT))


if __name__ == "__main__":
    main()
