"""Exercise the LangGraph task without a running worker or a model."""

import json
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from fastworker.tasks.models import TaskResult, TaskStatus


@pytest.mark.parametrize(
    ("text", "words", "unique_words"),
    [
        ("Hello   FastWorker\nHELLO", ["hello", "fastworker", "hello"], 2),
        ("Café café", ["café", "café"], 1),
        ("  ", [], 0),
    ],
)
def test_analyze_text(text, words, unique_words):
    pytest.importorskip("langgraph")
    from fastworker.examples.langgraph_example import analyze_text

    state = analyze_text(text)

    assert state == {
        "text": text,
        "words": words,
        "word_count": len(words),
        "unique_count": unique_words,
    }
    assert json.loads(json.dumps(state)) == state


def test_submit_and_poll(monkeypatch):
    pytest.importorskip("langgraph")
    from fastworker.examples import langgraph_example as example

    # TestClient without a context manager skips worker discovery during lifespan.
    client = TestClient(example.app)
    delay = AsyncMock(return_value="run-1")
    pending = TaskResult(task_id="run-1", status=TaskStatus.PENDING)
    finished = TaskResult(task_id="run-1", status=TaskStatus.SUCCESS, result={"word_count": 2})
    lookup = AsyncMock(side_effect=[None, finished, None])
    monkeypatch.setattr(example.fw, "delay", delay)
    monkeypatch.setattr(example.fw, "get_task_result", lookup)
    monkeypatch.setattr(example.fw, "get_result", {"run-1": pending}.get)

    response = client.post("/runs", json={"text": "two words"})
    assert response.status_code == 202
    assert response.json() == {"task_id": "run-1"}
    delay.assert_awaited_once_with("analyze_text", "two words")

    assert client.get("/runs/run-1").json()["status"] == "pending"
    lookup.assert_awaited_once_with("run-1")
    assert client.get("/runs/run-1").json() == {
        "task_id": "run-1",
        "status": "success",
        "result": {"word_count": 2},
    }
    assert client.get("/runs/unknown").status_code == 404
