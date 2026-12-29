"""Entraîne le modèle ADKAR et l'enregistre dans models/model.joblib.

Lancement : python -m ml.train

1. Lit les textes (Silver) et les étapes données par le LLM (clean/classified.parquet), joints sur verbatim_id.
   C'est la règle du contrat tant que la zone Gold n'existe pas (docs/data-contract.md).
2. Retire les 90 textes annotés à la main (eval/test_set.csv) : ils servent seulement à l'évaluation finale.
3. Découpe en train et test (stratifié, random_state=42), entraîne le Pipeline sur le train seulement.
4. Affiche les scores face à « toujours l'étape la plus fréquente », et le score sur les 90 textes annotés.
5. Garde la trace de l'entraînement dans MLflow (expérience adkar-sklearn) : paramètres, scores et modèle.
6. Enregistre le modèle en local (models/model.joblib), puis dans S3 sous sa version
   (models/<model_version>/model.joblib) et met à jour models/latest.json, que lira le scoring (J07).
"""
import json
import os
import subprocess
import time
from pathlib import Path

import boto3
import joblib
import mlflow
import pandas as pd
from dotenv import load_dotenv
from sklearn.dummy import DummyClassifier
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.model_selection import train_test_split

from ml.features import RANDOM_STATE, build_pipeline

ROOT = Path(__file__).resolve().parents[1]
TEST_SET = ROOT / "eval" / "test_set.csv"
MODEL_PATH = ROOT / "models" / "model.joblib"
EXPERIMENT = "adkar-sklearn"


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


def evaluate_annotated(model, test_set: pd.DataFrame) -> dict:
    """Score sur les 90 textes annotés à la main (jamais vus à l'entraînement) : la vraie mesure de qualité."""
    y_true, pred = test_set["adkar_humain"], model.predict(test_set["text"])
    always_none = ["none"] * len(test_set)
    return {
        "annotated_accuracy": accuracy_score(y_true, pred),
        "annotated_f1_macro": f1_score(y_true, pred, average="macro", zero_division=0),
        "annotated_ref_accuracy": accuracy_score(y_true, always_none),
        "annotated_ref_f1_macro": f1_score(y_true, always_none, average="macro", zero_division=0),
    }


def git_commit() -> str:
    """7 premiers caractères du commit actuel (GIT_COMMIT si git n'est pas disponible, par exemple dans Docker)."""
    try:
        return subprocess.check_output(["git", "rev-parse", "--short=7", "HEAD"], cwd=ROOT, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return os.environ.get("GIT_COMMIT", "nocommit")[:7]


def make_model_version(commit: str, ts: float | None = None) -> str:
    """model_version du contrat : date d'entraînement (UTC) + 7 caractères du commit, ex. 2026-12-29-a1b2c3d."""
    return time.strftime("%Y-%m-%d", time.gmtime(ts)) + "-" + commit[:7]


def publish(model_path: Path, bucket: str, model_version: str, info: dict, s3=None) -> str:
    """Range le modèle dans S3 sous sa version, puis met à jour models/latest.json (dans cet ordre :
    latest.json ne pointe jamais vers un modèle absent)."""
    s3 = s3 or boto3.client("s3")
    key = f"models/{model_version}/model.joblib"
    s3.upload_file(str(model_path), bucket, key)
    latest = {"model_version": model_version, "model_key": key, **info}
    s3.put_object(Bucket=bucket, Key="models/latest.json", Body=json.dumps(latest, indent=2))
    return key


def save(model, path: Path = MODEL_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, path)
    return path


def main() -> None:
    load_dotenv()
    bucket = os.environ["S3_BUCKET"]
    df = load_labeled(bucket)
    test_set = pd.read_csv(TEST_SET).dropna(subset=["text", "adkar_humain"])
    df = prepare(df, set(test_set["verbatim_id"]))
    print(f"{len(df)} textes utilisables (textes annotés à la main retirés)")

    commit = git_commit()
    model_version = make_model_version(commit)
    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name=model_version) as run:
        model, s = train(df)
        a = evaluate_annotated(model, test_set)
        print(f"{s['n_train']} textes pour entraîner, {s['n_test']} pour tester, vocabulaire de {s['vocabulary']} termes")
        print(f"Modèle                    : accuracy {s['accuracy']:.3f}, F1 macro {s['f1_macro']:.3f}")
        print(f"Toujours le plus fréquent : accuracy {s['ref_accuracy']:.3f}, F1 macro {s['ref_f1_macro']:.3f}")
        print(s["report"])
        print(f"90 textes annotés : modèle accuracy {a['annotated_accuracy']:.3f}, F1 macro {a['annotated_f1_macro']:.3f} "
              f"| toujours « none » accuracy {a['annotated_ref_accuracy']:.3f}")

        clf = model.named_steps["clf"]
        tfidf = model.named_steps["tfidf"]
        mlflow.log_params({
            "model_version": model_version, "git_commit": commit, "data": "clean/verbatims + clean/classified",
            "n_labeled": len(df), "n_train": s["n_train"], "n_test": s["n_test"], "n_annotated": len(test_set),
            "tfidf_ngram_range": str(tfidf.ngram_range), "tfidf_min_df": tfidf.min_df, "vocabulary": s["vocabulary"],
            "clf": type(clf).__name__, "class_weight": clf.class_weight, "max_iter": clf.max_iter,
        })
        mlflow.log_metrics({k: s[k] for k in ("accuracy", "f1_macro", "ref_accuracy", "ref_f1_macro")} | a)
        mlflow.log_text(s["report"], "classification_report.txt")

        path = save(model)
        mlflow.log_artifact(str(path))
        key = publish(path, bucket, model_version,
                      {"trained_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "mlflow_run_id": run.info.run_id,
                       "f1_macro_annotated": round(a["annotated_f1_macro"], 3)})
    print("Modèle enregistré :", path.relative_to(ROOT))
    print(f"Modèle publié     : s3://{bucket}/{key} (models/latest.json -> {model_version})")
    print(f"Run MLflow        : expérience {EXPERIMENT}, run {model_version}")


if __name__ == "__main__":
    main()
