"""API de l'Assistant ADKAR : 4 routes."""
import os
import pandas as pd
import time
from fastapi import Request
from monitoring.logger import log_event
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from etl.transform import anonymize
from rag.classify import classify
from rag.plan import make_plan

load_dotenv()
app = FastAPI(title="Assistant ADKAR", version="1.0")
STAGES = ["Awareness", "Desire", "Knowledge", "Ability", "Reinforcement"]

@app.middleware("http")
async def measure(request: Request, call_next):
    start = time.perf_counter()                       # on lance le chronomètre
    status = 500
    try:
        response = await call_next(request)           # la route fait son travail
        status = response.status_code
        return response
    finally:                                          # dans tous les cas, même en cas d'erreur
        latency_ms = round((time.perf_counter() - start) * 1000)
        if request.url.path not in ("/health", "/metrics"):   # on ne compte pas la surveillance elle-même
            log_event(path=request.url.path, status=status, latency_ms=latency_ms)

# --- Les "formulaires" acceptés par l'API (Pydantic vérifie leur format tout seul) ---
class VerbatimIn(BaseModel):
    text: str = Field(min_length=10, max_length=3000)

class PlanIn(BaseModel):
    stage: str
    question: str = Field("Comment débloquer l'adoption ?", max_length=500)   # interface publique : on borne le coût

def load_classified() -> pd.DataFrame:
    return pd.read_parquet(f"s3://{os.environ['S3_BUCKET']}/clean/classified.parquet")

# --- Les routes ---
@app.get("/health")
def health():
    """L'app est-elle vivante ? (utilisé par la surveillance au J8)"""
    return {"status": "ok"}

@app.post("/analyze")
def analyze(v: VerbatimIn):
    """Classe un nouveau verbatim selon ADKAR."""
    out = classify(anonymize(v.text))                 # e-mails, liens et @pseudos masqués avant l'envoi au LLM
    log_event(event="prediction", adkar_stage=out.get("adkar_stage"), prompt_version=out.get("prompt_version"))
    return out

@app.get("/stats")
def stats():
    """Répartition des frictions par étape et par thème, pour le tableau de bord."""
    df = load_classified()
    frictions = df[
    (df["friction"].fillna(False).astype(bool))
    & (df["adkar_stage"] != "none")
]
    return {
        "total_verbatims": int(len(df)),
        "total_frictions": int(len(frictions)),
        "par_etape": {k: int(v) for k, v in frictions["adkar_stage"].value_counts().items()},
        "top_themes": {k: int(v) for k, v in frictions["theme"].value_counts().head(5).items()},
        "derniere_maj": str(df["ingested_on"].max()),
    }

@app.post("/action-plan")
def action_plan(p: PlanIn):
    """Génère un plan d'action (RAG) pour une étape ADKAR."""
    if p.stage not in STAGES:
        raise HTTPException(status_code=400, detail=f"stage doit être parmi {STAGES}")
    return make_plan(p.stage, anonymize(p.question))  # comme /analyze : rien d'identifiant n'est envoyé au LLM


@app.get("/metrics")
def metrics(hours: int = 24):
    """Chiffres de santé calculés à partir de logs/api.jsonl."""
    try:
        df = pd.read_json("logs/api.jsonl", lines=True)
    except (ValueError, FileNotFoundError):
        return {"requests": 0, "error_rate": 0, "latency_avg_ms": 0, "latency_p95_ms": 0, "par_route": {}}
    if df.empty or "ts" not in df.columns:      # journal vide : pas de plantage
        return {"requests": 0, "error_rate": 0, "latency_avg_ms": 0, "latency_p95_ms": 0, "par_route": {}}
    df = df[df["ts"] > time.time() - hours * 3600]
    req = df[df["latency_ms"].notna()] if "latency_ms" in df.columns else df.iloc[0:0]
    if len(req) == 0:
        return {"requests": 0, "error_rate": 0, "latency_avg_ms": 0, "latency_p95_ms": 0, "par_route": {}}
    return {
        "periode_h": hours,
        "requests": int(len(req)),
        "error_rate": round(float((req["status"] >= 500).mean()), 3),
        "latency_avg_ms": int(req["latency_ms"].mean()),
        "latency_p95_ms": int(req["latency_ms"].quantile(0.95)),
        "par_route": {k: int(v) for k, v in req.groupby("path")["latency_ms"].median().items()},
    }