"""Ingestion : récupère les commentaires Hacker News et les dépose bruts dans S3."""
import json, os, sys, time, uuid
from datetime import datetime, timezone
import boto3, requests
from botocore.exceptions import ClientError
from dotenv import load_dotenv
from tenacity import retry, stop_after_attempt, wait_exponential

def _log_retry(state):
    print(f"  Échec ({state.outcome.exception()}), nouvel essai n°{state.attempt_number + 1}...")

RETRY = retry(stop=stop_after_attempt(3),                      # 3 essais au maximum
              wait=wait_exponential(multiplier=2, min=2, max=16),  # attend 2 s, puis 4 s
              before_sleep=_log_retry,
              reraise=True)                                    # après le 3e échec, l'erreur remonte (et déclenche l'alerte ETL)

load_dotenv()                                   # lit le fichier .env
BUCKET = os.environ["S3_BUCKET"]                # nom du bucket, jamais écrit en dur dans le code
s3 = boto3.client("s3")                         # la "télécommande" pour parler à S3
API = "https://hn.algolia.com/api/v1/search_by_date"
# Mots-clés retenus au J1 (voir notebooks/explore_hn.ipynb et le README)
QUERIES = ['"my job" AI', '"my company" AI', '"my team" AI',
           '"my employer" AI', '"my coworkers" AI', '"my manager" AI']

def already_in_s3(key: str) -> bool:
    """Vrai si le fichier existe déjà dans S3 (c'est ce qui rend le script idempotent)."""
    try:
        s3.head_object(Bucket=BUCKET, Key=key)  # demande les infos du fichier
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "404":  # 404 = le fichier n'existe pas
            return False
        raise                                   # autre erreur (droits, réseau...) : on s'arrête

@RETRY
def fetch(query: str, since_ts: int) -> list:
    """Appelle l'API pour un mot-clé, uniquement les commentaires postérieurs à since_ts."""
    params = {"query": query, "tags": "comment",
              "restrictSearchableAttributes": "comment_text",  # cherche dans le commentaire, pas dans le titre du fil
              "hitsPerPage": 1000,                             # maximum de l'API
              "numericFilters": f"created_at_i>{since_ts}"}
    r = requests.get(API, params=params, timeout=15)
    r.raise_for_status()                        # erreur HTTP (500, 429...) -> exception -> @RETRY réessaie
    hits = r.json()["hits"]
    if len(hits) >= params["hitsPerPage"]:      # l'API plafonne à 1000 : on prévient au lieu de perdre en silence
        print(f"  ATTENTION : '{query}' a atteint 1000 résultats, certains manquent. Réduire le nombre de jours.")
    return hits

def get_run_id() -> str:
    """Identifiant de la tentative : fourni par le runner (variable RUN_ID), sinon créé ici (script lancé seul)."""
    return os.environ.get("RUN_ID") or str(uuid.uuid4())

def stamp(hit: dict, query: str, run_id: str, now: int) -> dict:
    """Ajoute au commentaire brut ses informations d'origine, avant son dépôt dans Bronze (jamais modifié ensuite)."""
    hit["_query"] = query                       # quel mot-clé l'a trouvé
    hit["_ingested_at"] = now                   # quand il a été collecté (timestamp Unix)
    hit["batch_id"] = datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%d")  # lot = date UTC de la collecte
    hit["run_id"] = run_id                      # tentative qui l'a écrit (change à chaque lancement)
    return hit

def ingest(days: int) -> None:
    since_ts = int(time.time()) - days * 24 * 3600   # "maintenant moins N jours", en secondes
    run_id = get_run_id()
    print(f"run_id = {run_id}")
    new, skipped = 0, 0
    for q in QUERIES:
        for hit in fetch(q, since_ts):
            key = f"raw/hn/{hit['objectID']}.json"
            if already_in_s3(key):
                skipped += 1
                continue
            stamp(hit, q, run_id, int(time.time()))
            s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(hit))
            new += 1
        print(f"  mot-clé '{q}' traité")
        time.sleep(1)                               # politesse envers l'API
    print(f"Ingestion terminée : {new} nouveaux, {skipped} déjà présents")

if __name__ == "__main__":
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 2   # par défaut : 2 derniers jours
    ingest(days)
