"""Run a two-node LangGraph task behind FastAPI without a model or API keys.

From the repository root, run each command in a separate terminal:

    uv run --group examples fastworker control-plane --no-gui --task-modules fastworker.examples.langgraph_example
    uv run --group examples uvicorn fastworker.examples.langgraph_example:app

After the API starts, open http://127.0.0.1:8000/docs in a browser.
Try POST /runs with {"text": "Hello FastWorker hello"}, then copy task_id
into GET /runs/{task_id}. Poll until status is "success". The result should
have word_count 3 and unique_count 2.
"""

from typing import NotRequired, TypedDict

from fastapi import FastAPI, HTTPException
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from fastworker import task
from fastworker.integration.fastapi import FastWorker

app = FastAPI(title="LangGraph on FastWorker")
fw = FastWorker(app)


class TextInput(BaseModel):
    text: str


class TextState(TypedDict):
    text: str
    words: NotRequired[list[str]]
    word_count: NotRequired[int]
    unique_count: NotRequired[int]


def tokenize(state: TextState) -> dict:
    return {"words": state["text"].casefold().split()}


def summarize(state: TextState) -> dict:
    words = state["words"]
    return {"word_count": len(words), "unique_count": len(set(words))}


@task
def analyze_text(text: str) -> dict:
    """Build and run the graph in the worker, keeping only JSON data in state."""
    graph = StateGraph(TextState)
    graph.add_node("tokenize", tokenize)
    graph.add_node("summarize", summarize)
    graph.add_edge(START, "tokenize")
    graph.add_edge("tokenize", "summarize")
    graph.add_edge("summarize", END)
    return graph.compile().invoke({"text": text})


@app.post("/runs", status_code=202)
async def start_run(payload: TextInput):
    task_id = await fw.delay("analyze_text", payload.text)
    return {"task_id": task_id}


@app.get("/runs/{task_id}")
async def get_run(task_id: str):
    result = await fw.get_task_result(task_id)
    if result is None:
        # The local client knows about pending tasks before a result is cached.
        result = fw.get_result(task_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Unknown task ID")
    return {"task_id": task_id, "status": result.status.value, "result": result.result}
