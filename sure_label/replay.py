"""Replay a repo's already-labelled issues and show what sure-label would have done.

    python -m sure_label.replay OWNER/REPO --config examples/scikit-learn.json --n 200 [--out results/x.json]

Fetches closed issues from the public GitHub API (set GITHUB_TOKEN for higher rate limits), keeps issues
that carry exactly one of the configured labels (the maintainers' label is the right answer), asks the
local decision model, and prints: share labelled automatically, accuracy on those, share left for a human.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .core import classify, issue_text, load_config


def fetch_issues(repo: str, labels: set[str], n: int) -> list[dict]:
    """Search closed issues label by label (the same number per label, so a majority label cannot
    inflate the score), keep issues that carry exactly one configured label, interleave the labels."""
    import random
    import time
    import urllib.parse
    hdr = {"Accept": "application/vnd.github+json", "User-Agent": "sure-label-replay"}
    if os.environ.get("GITHUB_TOKEN"):
        hdr["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    per = -(-n // len(labels))
    seen, pools = set(), {}
    for lab in sorted(labels):
        q = urllib.parse.quote(f'repo:{repo} is:issue is:closed label:"{lab}"')
        url = f"https://api.github.com/search/issues?q={q}&per_page=100&sort=created&order=desc"
        items = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=60).read())["items"]
        pool = []
        for it in items:
            mine = [l["name"] for l in it["labels"] if l["name"] in labels]
            if len(mine) == 1 and it["number"] not in seen:
                seen.add(it["number"])
                pool.append({"number": it["number"], "title": it["title"], "body": it.get("body") or "",
                             "truth": mine[0], "url": it["html_url"]})
        pools[lab] = pool[:per]
        time.sleep(7)  # unauthenticated search allows 10 requests a minute
    out = [it for lab in pools for it in pools[lab]]
    random.Random(0).shuffle(out)
    return out[:n]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("--config", required=True)
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--server", default="http://127.0.0.1:8080")
    ap.add_argument("--parallel", type=int, default=4)
    ap.add_argument("--issues", help="read issues from this JSON file instead of the GitHub API")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = load_config(a.config)
    labels = cfg["labels"]
    issues = json.load(open(a.issues, encoding="utf-8")) if a.issues else fetch_issues(a.repo, set(labels), a.n)
    issues = issues[:a.n]
    print(f"{len(issues)} labelled issues from {a.repo}; asking the local model...", flush=True)

    def run(it):
        v = classify(issue_text(it["title"], it["body"]), labels, cfg["threshold"], a.server, cfg.get("question"))
        return {**{k: it[k] for k in ("number", "truth", "url", "title")}, "label": v.label,
                "confidence": round(v.confidence, 3), "sure": v.sure, "seconds": round(v.seconds, 1)}

    with ThreadPoolExecutor(a.parallel) as ex:
        rows = list(ex.map(run, issues))
    summarize(rows, cfg["threshold"])
    if a.out:
        json.dump({"repo": a.repo, "threshold": cfg["threshold"], "rows": rows}, open(a.out, "w", encoding="utf-8"), indent=1)


def summarize(rows, threshold):
    n = len(rows)
    sure = [r for r in rows if r["sure"]]
    right = sum(r["label"] == r["truth"] for r in sure)
    all_right = sum(r["label"] == r["truth"] for r in rows)
    print(f"\nconfidence threshold {threshold}")
    print(f"  labelled automatically: {len(sure)}/{n} ({len(sure) / n:.0%}), right on {right}/{len(sure)} "
          f"({right / max(len(sure), 1):.1%})")
    print(f"  left as needs-triage:   {n - len(sure)}/{n} ({(n - len(sure)) / n:.0%})")
    print(f"  (if it labelled everything: {all_right / n:.1%} right)")
    wrong = [r for r in sure if r["label"] != r["truth"]][:5]
    if wrong:
        print("  examples of confident mistakes:")
        for r in wrong:
            print(f"    #{r['number']} said {r['label']!r}, maintainers said {r['truth']!r}: {r['title'][:70]}")


if __name__ == "__main__":
    main()
