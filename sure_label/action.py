"""Entry point inside the GitHub Action: label the issue from the event payload.

Reads GITHUB_EVENT_PATH, asks the local decision server, then applies either the chosen label (if sure)
or the unsure label via the GitHub REST API with GITHUB_TOKEN. Writes a short line to the job summary.

Events:
  opened  - label the new issue (unless it already has one of the configured labels).
  edited  - only for issues still marked with the unsure label, and only when the title or body changed:
            ask again, and if the model is now sure, swap the unsure label for the chosen one.
            If it is still unsure, leave the issue alone.

`python -m sure_label.action --check` only decides whether the event needs the model and writes
run=true/false to GITHUB_OUTPUT, so the Action can skip restoring the 4 GB model when there is nothing to do.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request

from .core import classify, issue_text, load_config


def gh(method: str, path: str, data=None):
    req = urllib.request.Request("https://api.github.com" + path, method=method,
                                 data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"],
                                          "Accept": "application/vnd.github+json",
                                          "User-Agent": "sure-label"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read() or b"null")


def should_run(event: dict, cfg: dict) -> tuple[bool, str]:
    """Decide whether this issue event needs the model. Returns (run, reason)."""
    issue = event.get("issue")
    if not issue:
        return False, "not an issue event"
    have = {l["name"] for l in issue.get("labels", [])}
    if have & set(cfg["labels"]):
        return False, "issue already has one of the labels"
    action = event.get("action", "opened")
    if action == "opened":
        return True, "new issue"
    if action == "edited":
        if cfg["unsure_label"] not in have:
            return False, f"edited, but not marked `{cfg['unsure_label']}`"
        if not set(event.get("changes") or {}) & {"title", "body"}:
            return False, "edited, but title and body unchanged"
        return True, f"edited while marked `{cfg['unsure_label']}`"
    return False, f"ignoring '{action}' events"


def summary(text: str):
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cfg = load_config(os.environ.get("SURE_LABEL_CONFIG", ".github/sure-label.json"))
    event = json.load(open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8"))
    run, reason = should_run(event, cfg)
    if "--check" in argv:
        print(("running: " if run else "skipping: ") + reason)
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                f.write(f"run={'true' if run else 'false'}\n")
        if not run:
            summary(f"sure-label skipped: {reason}\n")
        return 0
    if not run:
        print("nothing to do: " + reason)
        return 0

    issue = event["issue"]
    edited = event.get("action") == "edited"
    repo = os.environ["GITHUB_REPOSITORY"]
    v = classify(issue_text(issue["title"], issue.get("body")), cfg["labels"], cfg["threshold"],
                 os.environ.get("SURE_LABEL_SERVER", "http://127.0.0.1:8080"), cfg.get("question"))
    dry = os.environ.get("SURE_LABEL_DRY_RUN") == "true"
    head = (f"#{issue['number']}{' (edited)' if edited else ''}: best guess **{v.label}** at confidence "
            f"{v.confidence:.2f} (threshold {cfg['threshold']})")
    if edited and not v.sure:
        line = f"{head} -> still unsure, left `{cfg['unsure_label']}` in place in {v.seconds:.0f}s"
    else:
        chosen = v.label if v.sure else cfg["unsure_label"]
        if not dry:
            if edited:
                gh("DELETE", f"/repos/{repo}/issues/{issue['number']}/labels/"
                   + urllib.parse.quote(cfg["unsure_label"], safe=""))
            gh("POST", f"/repos/{repo}/issues/{issue['number']}/labels", {"labels": [chosen]})
        swap = f"replaced `{cfg['unsure_label']}` with" if edited else "applied"
        line = f"{head} -> {swap} `{chosen}`{' (dry run)' if dry else ''} in {v.seconds:.0f}s"
    print(line)
    table = "".join(f"| {k} | {p:.2f} |\n" for k, p in sorted(v.probabilities.items(), key=lambda kv: -kv[1]))
    summary(line + "\n\n| label | probability |\n|---|---|\n" + table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
