"""Test de bout en bout : le vrai runner et les vraies étapes, de la collecte à l'indexation, deux nuits de suite.
Seuls l'extérieur est simulé : S3 (en mémoire), l'API Hacker News, le LLM, ChromaDB et Discord."""
import os
os.environ.setdefault("LLM_API_KEY", "cle-de-test")
os.environ.setdefault("S3_BUCKET", "bucket-de-test")

import io
import json
from types import SimpleNamespace
import pandas as pd
import pytest
from botocore.exceptions import ClientError
import etl.extract, etl.ingest, etl.load, etl.run_classify, etl.run_clean
import pipeline.runner as runner
import rag.index

TEXT = "My manager asked our whole team to adopt an AI assistant for code reviews, and week {} was really hard."


class MemoryS3:
    def __init__(self):
        self.files = {}

    def put_object(self, Bucket, Key, Body):
        self.files[Key] = Body if isinstance(Body, bytes) else Body.encode()

    def get_object(self, Bucket, Key):
        if Key not in self.files:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(self.files[Key])}

    def head_object(self, Bucket, Key):
        if Key not in self.files:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")

    def get_paginator(self, name):
        return SimpleNamespace(paginate=lambda Bucket, Prefix: [
            {"Contents": [{"Key": k} for k in sorted(self.files) if k.startswith(Prefix)]}])

    def parquet(self, key):
        return pd.read_parquet(io.BytesIO(self.files[key]))


class MemoryChroma:
    def __init__(self):
        self.chunks = {}

    def count(self):
        return len(self.chunks)

    def upsert(self, ids, documents, embeddings, metadatas=None):
        self.chunks.update(zip(ids, metadatas or [None] * len(ids)))


@pytest.fixture
def world(monkeypatch):
    w = SimpleNamespace(s3=MemoryS3(), chroma={}, alerts=[], hits=[], classified=[])
    real_read = pd.read_parquet

    def read_parquet(path, *args, **kwargs):
        if not str(path).startswith("s3://"):
            return real_read(path, *args, **kwargs)
        key = path.split("/", 3)[3]
        if key not in w.s3.files:
            raise FileNotFoundError(key)
        return real_read(io.BytesIO(w.s3.files[key]))

    def classify(text):
        w.classified.append(text)
        return {"adkar_stage": "Desire", "friction": True, "theme": "adoption", "sentiment": "negatif",
                "justification": "test", "prompt_version": "v2"}

    collection = lambda name: w.chroma.setdefault(name, MemoryChroma())
    for module in (etl.ingest, etl.extract, etl.load):
        monkeypatch.setattr(module, "s3", w.s3)
    monkeypatch.setattr(pd, "read_parquet", read_parquet)
    monkeypatch.setattr(etl.ingest, "QUERIES", ["q1", "q2"])
    monkeypatch.setattr(etl.ingest, "fetch", lambda q, since: [dict(h) for h in w.hits])
    monkeypatch.setattr(etl.run_classify, "classify", classify)
    monkeypatch.setattr(etl.run_classify, "get_collection", collection)
    monkeypatch.setattr(rag.index, "get_collection", collection)
    monkeypatch.setattr(rag.index, "embed", lambda texts: [[0.0]] * len(texts))
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(runner, "alert", w.alerts.append)
    monkeypatch.setattr(runner, "load_dotenv", lambda: None)
    monkeypatch.setattr(etl.run_clean, "load_dotenv", lambda: None)
    for name, value in {"LLM_API_KEY": "cle-de-test", "HASH_SALT": "sel-de-test", "RUN_ID": "avant"}.items():
        monkeypatch.setenv(name, value)
    return w


def hit(i, text=None):
    return {"objectID": str(i), "comment_text": text or TEXT.format(i), "author": f"pseudo_{i}",
            "story_title": "AI at work", "created_at": "2026-12-30T10:00:00Z"}


def test_two_nights_from_collection_to_index(world):
    # 1re nuit : 3 commentaires, dont un trop court
    world.hits = [hit(1), hit(2), hit(3, "Too short")]
    assert runner.main([]) == 0
    gold = world.s3.parquet("gold/verbatims_gold.parquet")
    assert sorted(gold["verbatim_id"]) == ["hn_1", "hn_2"]
    assert (gold["adkar_stage"] == "Desire").all()
    assert set(world.chroma["verbatims"].chunks) == {"hn_1_0", "hn_2_0"}
    raw_before = world.s3.files["raw/hn/1.json"]

    # 2e nuit : un seul nouveau commentaire. Rien en double, Bronze intact, un seul nouvel appel au LLM
    world.hits = [hit(1), hit(2), hit(4)]
    assert runner.main([]) == 0
    gold = world.s3.parquet("gold/verbatims_gold.parquet")
    assert sorted(gold["verbatim_id"]) == ["hn_1", "hn_2", "hn_4"]
    assert len(world.classified) == 3
    assert world.s3.files["raw/hn/1.json"] == raw_before
    (manifest,) = [json.loads(v) for k, v in world.s3.files.items() if k.startswith("raw/batches/")]
    assert [r["counts"]["written"] for r in manifest["runs"]] == [3, 1]
    assert world.alerts == []


def test_no_pseudonym_after_bronze(world):
    world.hits = [hit(1), hit(2)]
    runner.main([])
    for key in ("clean/verbatims.parquet", "clean/classified.parquet", "gold/verbatims_gold.parquet"):
        assert "pseudo_" not in world.s3.parquet(key).to_csv(), key
