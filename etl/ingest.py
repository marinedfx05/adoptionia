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

DAYS = 2                                        # fenêtre de collecte par défaut (réglage du CRON)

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
    hit["batch_id"] = to_batch_id(now)          # lot = date UTC de la collecte
    hit["run_id"] = run_id                      # tentative qui l'a écrit (change à chaque lancement)
    return hit

def to_batch_id(ts: int) -> str:
    """Lot = date UTC d'un instant (timestamp Unix), au format AAAA-MM-JJ."""
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")

def reconcile(counts: dict) -> bool:
    """Rapprochement des comptes : chaque identifiant reçu doit être déjà présent, écrit ou en erreur."""
    return counts["received"] == counts["already_present"] + counts["written"] + counts["errors"]

def read_manifest(key: str) -> dict:
    """Relit le manifeste du lot s'il existe (2e lancement le même jour), sinon en commence un vide."""
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
    except ClientError as e:
        if e.response["Error"]["Code"] in ("404", "NoSuchKey"):
            return {"batch_id": key.split("/")[-1].removesuffix(".json"), "runs": []}
        raise

def write_manifest(batch_id: str, run: dict) -> str:
    """Ajoute ce lancement au manifeste raw/batches/<batch_id>.json (un lancement = une entrée, rien n'est écrasé)."""
    key = f"raw/batches/{batch_id}.json"
    manifest = read_manifest(key)
    manifest["runs"].append(run)
    s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(manifest, indent=2))
    return key

def ingest(days: int) -> dict:
    now = int(time.time())                      # un seul instant pour tout le lancement : un seul lot
    since_ts = now - days * 24 * 3600           # "maintenant moins N jours", en secondes
    run_id = get_run_id()
    batch_id = to_batch_id(now)
    print(f"batch_id = {batch_id}, run_id = {run_id}")

    # 1. Collecte : un même commentaire peut sortir sur plusieurs mots-clés -> on garde le premier (identifiant unique)
    per_query, hits_by_id = {}, {}
    for q in QUERIES:
        hits = fetch(q, since_ts)
        per_query[q] = len(hits)
        for hit in hits:
            hits_by_id.setdefault(str(hit["objectID"]), (q, hit))
        print(f"  mot-clé '{q}' : {len(hits)} résultats")
        time.sleep(1)                           # politesse envers l'API

    # 2. Dépôt dans Bronze : chaque identifiant finit dans une seule des trois cases
    written_ids, error_ids, already = [], [], 0
    for object_id, (q, hit) in hits_by_id.items():
        key = f"raw/hn/{object_id}.json"
        try:
            if already_in_s3(key):
                already += 1
                continue
            stamp(hit, q, run_id, now)
            s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(hit))
            written_ids.append(object_id)
        except Exception as e:                  # on continue : le manifeste doit dire ce qui a échoué
            print(f"  ERREUR sur {object_id} : {e}")
            error_ids.append(object_id)

    # 3. Rapprochement des comptes et manifeste du lot
    counts = {"received": len(hits_by_id), "already_present": already,
              "written": len(written_ids), "errors": len(error_ids)}
    run = {"run_id": run_id, "started_at": now, "days": days, "counts": counts,
           "per_query": per_query, "max_per_query": max(per_query.values(), default=0), "api_cap": 1000,
           "reconciled": reconcile(counts), "written_ids": written_ids, "error_ids": error_ids}
    key = write_manifest(batch_id, run)
    print(f"Ingestion terminée : {counts['received']} reçus, {counts['already_present']} déjà présents, "
          f"{counts['written']} écrits, {counts['errors']} en erreur -> manifeste {key}")

    # Échec visible : l'exception arrête le runner (pipeline/runner.py), qui envoie l'alerte Discord
    if not run["reconciled"]:
        raise RuntimeError(f"Comptes non rapprochés pour le lot {batch_id} : {counts}")
    if error_ids:
        raise RuntimeError(f"{len(error_ids)} commentaires non écrits dans Bronze (lot {batch_id}), voir {key}")
    return run

def main(ctx: dict | None = None) -> dict:
    """Étape « ingest » du runner. Le run_id arrive par la variable RUN_ID ; le lot est la date UTC de la collecte."""
    counts = ingest(DAYS)["counts"]
    return {"rows_in": counts["received"], "rows_out": counts["written"]}

if __name__ == "__main__":
    days = int(sys.argv[1]) if len(sys.argv) > 1 else DAYS
    ingest(days)
