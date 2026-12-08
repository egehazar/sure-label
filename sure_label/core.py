"""sure-label core: ask a local decision model which label fits an issue, and how sure it is.

Talks to llama.cpp's /v1/systemone endpoint (stock llama-server, any decision model such as Kev-4B).
Standard library only, so it runs on a bare GitHub runner.
"""
from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass

MAX_CHARS = 1500  # title + start of the body; enough to tell the type, keeps CPU time low


@dataclass
class Verdict:
    label: str            # best label
    confidence: float     # 0 = all labels equally likely, 1 = certain
    probabilities: dict   # label -> probability
    sure: bool            # confidence >= threshold
    seconds: float


def issue_text(title: str, body: str | None) -> str:
    return (title.strip() + "\n\n" + (body or "").strip())[:MAX_CHARS]


def classify(text: str, labels: dict[str, str | None], threshold: float,
             server: str = "http://127.0.0.1:8080", question: str | None = None,
             retries: int = 3) -> Verdict:
    """labels maps each label name to a one-line description (or None)."""
    q = {"type": "choice",
         "instructions": question or "Which label fits this GitHub issue best?",
         "criteria": labels}
    body = json.dumps({"state": text, "questions": {"label": q}}).encode()
    req = urllib.request.Request(server.rstrip("/") + "/v1/systemone", body,
                                 {"Content-Type": "application/json"})
    last = None
    for attempt in range(retries):
        try:
            t = time.time()
            a = json.loads(urllib.request.urlopen(req, timeout=900).read())["answers"]["label"]
            return Verdict(a["choice"], float(a["confidence"]), a["probabilities"],
                           float(a["confidence"]) >= threshold, time.time() - t)
        except Exception as e:  # server still loading, transient error
            last = e
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"decision server failed: {last}")


def load_config(path: str) -> dict:
    """Config is JSON: {"labels": {name: description}, "threshold": 0.7, "unsure_label": "needs-triage"}."""
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg.setdefault("threshold", 0.7)
    cfg.setdefault("unsure_label", "needs-triage")
    if not cfg.get("labels") or len(cfg["labels"]) < 2:
        raise ValueError("config needs at least 2 labels")
    return cfg
