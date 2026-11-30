"""Extract : lit tous les fichiers bruts de S3 et les rassemble dans un tableau."""
import json, os
from concurrent.futures import ThreadPoolExecutor
import boto3, pandas as pd
from dotenv import load_dotenv

load_dotenv()
s3 = boto3.client("s3")
BUCKET = os.environ["S3_BUCKET"]

def list_keys(prefix: str) -> list:
    """Liste tous les fichiers sous un préfixe (S3 répond par pages de 1000 : on les parcourt toutes)."""
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        keys += [obj["Key"] for obj in page.get("Contents", [])]
    return keys

def read_json(key: str) -> dict:
    """Télécharge un fichier JSON de S3."""
    return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())

def load_raw_hn() -> pd.DataFrame:
    """Télécharge chaque JSON brut de raw/hn/ et les met dans un DataFrame.
    10 téléchargements en parallèle (= les 10 connexions par défaut du client S3) :
    environ 10 fois plus rapide qu'un par un. map garde l'ordre des fichiers."""
    with ThreadPoolExecutor(max_workers=10) as pool:
        rows = list(pool.map(read_json, list_keys("raw/hn/")))
    print(f"{len(rows)} fichiers bruts lus")
    return pd.DataFrame(rows)
