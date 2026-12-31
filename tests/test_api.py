"""Tests de la route /action-plan : la question du manager est anonymisée et limitée avant de partir au LLM."""
import os
os.environ.setdefault("LLM_API_KEY", "cle-de-test")
os.environ.setdefault("S3_BUCKET", "bucket-de-test")

import pytest
from pydantic import ValidationError
import api.main


def test_question_is_anonymized_before_llm(monkeypatch):
    received = []
    monkeypatch.setattr(api.main, "make_plan", lambda stage, question: received.append(question) or {})
    api.main.action_plan(api.main.PlanIn(stage="Desire", question="Que dire à bob@acme.com ?"))
    assert received == ["Que dire à [EMAIL] ?"]


def test_question_length_is_limited():
    with pytest.raises(ValidationError):
        api.main.PlanIn(stage="Desire", question="a" * 501)
