"""Entry point inside the GitHub Action: label the issue from the event payload.

Reads GITHUB_EVENT_PATH, asks the local decision server, then applies either the chosen label (if sure)
or the unsure label via the GitHub REST API with GITHUB_TOKEN. Writes a short line to the job summary.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request

from .core import classify, issue_text, load_config


def gh(method: str, path: str, data=None):
    req = urllib.request.Request("https://api.github.com" + path, method=method,
                                 data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"],
                                          "Accept": "application/vnd.github+json",
                                          "User-Agent": "sure-label"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read() or b"null")


def main():
    cfg = load_config(os.environ.get("SURE_LABEL_CONFIG", ".github/sure-label.json"))
    event = json.load(open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8"))
    issue = event["issue"]
    have = {l["name"] for l in issue.get("labels", [])}
    if have & set(cfg["labels"]):
        print("issue already has one of the labels; nothing to do")
        return
    v = classify(issue_text(issue["title"], issue.get("body")), cfg["labels"], cfg["threshold"],
                 os.environ.get("SURE_LABEL_SERVER", "http://127.0.0.1:8080"), cfg.get("question"))
    chosen = v.label if v.sure else cfg["unsure_label"]
    dry = os.environ.get("SURE_LABEL_DRY_RUN") == "true"
    if not dry:
        gh("POST", f"/repos/{os.environ['GITHUB_REPOSITORY']}/issues/{issue['number']}/labels", {"labels": [chosen]})
    line = (f"#{issue['number']}: best guess **{v.label}** at confidence {v.confidence:.2f} "
            f"(threshold {cfg['threshold']}) -> applied `{chosen}`{' (dry run)' if dry else ''} in {v.seconds:.0f}s")
    print(line)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(line + "\n\n| label | probability |\n|---|---|\n")
            for k, p in sorted(v.probabilities.items(), key=lambda kv: -kv[1]):
                f.write(f"| {k} | {p:.2f} |\n")


if __name__ == "__main__":
    sys.exit(main())
