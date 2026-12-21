"""Contrôle hebdomadaire de la qualité du modèle et de la dérive des données."""
import os, time
import mlflow, pandas as pd
from dotenv import load_dotenv
from sklearn.metrics import accuracy_score
from rag.classify import classify, PROMPT_VERSION
from monitoring.alerts import alert

load_dotenv()
BASELINE_ACC = 0.69            # <-- l'accuracy mesurée le 02/12 avec gpt-4.1 et le prompt v2 (62 sur 90) ; à mesurer à nouveau avec Mistral

# 1. Exactitude sur le jeu annoté
test = pd.read_csv("eval/test_set.csv").dropna(subset=["adkar_humain"])
preds = []
for t in test["text"]:
    preds.append(classify(t)["adkar_stage"])
    time.sleep(1)
acc = accuracy_score(test["adkar_humain"], preds)

# 2. Dérive : répartition ADKAR des 7 derniers jours vs les 30 jours d'avant
df = pd.read_parquet(f"s3://{os.environ['S3_BUCKET']}/clean/classified.parquet")
now = df["created_on"].max()
week = pd.Timedelta(days=7)
recent = df[df["created_on"] > now - week]["adkar_stage"].value_counts(normalize=True)
before = df[(df["created_on"] <= now - week) & (df["created_on"] > now - week - pd.Timedelta(days=30))]
before = before["adkar_stage"].value_counts(normalize=True)
shift = float((recent.reindex(before.index, fill_value=0) - before).abs().max()) if len(before) else 0.0

# 3. Part de réponses inutilisables
bad_rate = float(df["adkar_stage"].isin(["error"]).mean())

print(f"accuracy={acc:.0%}  plus grand écart de répartition={shift:.0%}  réponses inutilisables={bad_rate:.0%}")
mlflow.set_experiment("adkar-monitoring")
with mlflow.start_run(run_name=f"controle-{time.strftime('%Y-%m-%d')}"):
    mlflow.log_metrics({"accuracy": acc, "distribution_shift": shift, "bad_rate": bad_rate})
    mlflow.log_param("prompt_version", PROMPT_VERSION)

if acc < BASELINE_ACC - 0.10:
    alert(f"Qualité en baisse : accuracy {acc:.0%} (référence {BASELINE_ACC:.0%})")
if shift > 0.15:
    alert(f"Dérive des données : une étape ADKAR a varié de {shift:.0%} en une semaine")