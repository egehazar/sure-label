# sure-label

**Labels your new GitHub issues for free, and only when it's sure.**

A GitHub Action that runs a small open decision model (Kev-4B, Apache-2.0) *inside the Action* via stock
llama.cpp. No API key, no bill, no issue text sent to a third party. The model returns a probability for
every label; sure-label applies the top label only when the model is confident, and otherwise marks the
issue `Needs Triage` for a human. Wrong labels are worse than no label, so it would rather ask.

## Does it work? Replay a repo's own history

The proof is a replay: take issues the maintainers already labelled, hide the label, and see what
sure-label would have done. The maintainers' label is the right answer.

| Repo | Issues | Labelled automatically | Right on those | If it labelled everything |
|---|---|---|---|---|
| pandas-dev/pandas (5 labels, 40 each) | 200 | **71%** | **98.6%** (140/142) | 93.0% |
| scikit-learn/scikit-learn (5 labels, natural mix) | 260 | **63%** | **93.9%** | 86.2% |

Confidence threshold 0.7.

### Against hosted chat models

Same issues, same label descriptions; each hosted model was asked to name one label (low effort / low
reasoning). Per-issue answers are in [`results/compare/`](results/compare/).

| | pandas, all 200 | pandas, the 71% sure-label labels | scikit-learn, all 260 | scikit-learn, the 63% sure-label labels |
|---|---|---|---|---|
| **sure-label** (free, runs in the Action) | 93.0% | **98.6%** | 86.2% | **93.9%** |
| Claude Opus 5.5 | 96.0% | 98.6% | 85.8% | 93.9% |
| Claude Haiku 5.5 | 94.0% | 98.6% | 87.3% | 91.5% |
| DeepSeek V4 Pro | | | 88.1% | 93.9% |
| DeepSeek V4 Flash | | | 88.5% | 92.7% |

On the issues it labels, sure-label is as accurate as Claude Opus 5.5: on pandas both got the same 140 of those 142
right, and on scikit-learn each got one right that the other missed. The gap is in the issues sure-label isn't
sure about: there Opus is right 90% of the time on pandas against sure-label's 79%. That is why sure-label
sends those to a person instead of guessing. No model gets far past 88% on scikit-learn, because many of
its issues carry a label a reasonable person could dispute.

(Haiku sometimes answered with a title prefix such as "PERF" or "DOC"; those were mapped to the matching
label. Claude Opus 5.5 always answered with a label name.)

The two confident "mistakes" on pandas: one is an issue titled "ENH: ..." that maintainers tagged Bug,
the other a docs-link suggestion tagged Enhancement. Raising the threshold trades coverage for accuracy:

| pandas threshold | 0.5 | 0.6 | 0.7 | 0.8 |
|---|---|---|---|---|
| labelled | 91% | 84% | 71% | 58% |
| right on those | 96.7% | 97.6% | 98.6% | 99.1% |

Run the replay on your own repo before installing:

```bash
# start a local decision server (any llama.cpp release since b12655)
llama-server -m Kev-4B-Q8_0.gguf --port 8080 -np 4
python -m sure_label.replay OWNER/REPO --config my-labels.json --n 200
```

## Install

1. Add `.github/sure-label.json` with your labels and a one-line description of each
   (see [`examples/pandas.json`](examples/pandas.json)):

   ```json
   {
     "labels": {
       "Bug": "A bug report: it crashes, raises an error, or gives a wrong result.",
       "Enhancement": "A request for a new feature, option, or improvement.",
       "Docs": "About the documentation."
     },
     "threshold": 0.7,
     "unsure_label": "Needs Triage"
   }
   ```

2. Add the workflow from [`examples/workflow.yml`](examples/workflow.yml) and push it. The push run
   downloads the model once and caches it (issue-triggered runs are not allowed to save caches).
   Each issue run then writes the label probabilities to the job summary, so every decision can be checked:

   ```
   #2: best guess bug at confidence 0.88 (threshold 0.7) -> applied bug in 11s

   | label         | probability |
   |---------------|-------------|
   | bug           | 0.91        |
   | question      | 0.06        |
   | enhancement   | 0.03        |
   | documentation | 0.01        |
   ```

Set `dry-run: "true"` to only write verdicts to the job summary for a while before letting it label.

This repo labels its own issues with sure-label ([workflow](.github/workflows/sure-label.yml)).
On a free `ubuntu-latest` runner with the cache warm, an issue run takes about 1 minute end to end,
of which the model's decision is about 11 seconds.

## How it works

- `llama-server` (stock llama.cpp release, CPU build) serves the model's `/v1/systemone` decision
  endpoint. sure-label asks one pick-one question per issue: the labels and their descriptions are the
  options; the answer is a probability for each label plus a confidence score.
- The model file (4.5 GB) and server are cached with `actions/cache` by a push run on the default
  branch; issue runs restore that cache instead of downloading.
- An issue is title + the first ~1,500 characters of the body. On a laptop CPU, one issue takes 5–40 s.
- When an issue it marked unsure is edited (title or body), it asks again; if it is now sure, it swaps
  the unsure label for the chosen one. Edits to other issues are skipped before the model is restored,
  so they cost a few seconds of runner time.
- Standard-library Python only. Tests: `python -m unittest discover tests`.

## Limits

- Labels must be described in words the issue text can match: types (bug, docs, feature) work well;
  ownership labels ("team-x") need descriptions of what that team owns.
- It never changes a label a person chose. After an edit it only revisits issues it marked unsure,
  and if it is still unsure it leaves them alone.
- Numbers above are two repos with type labels. Run the replay on yours.

Built by Ege Hazar with AI coding agents (Claude) doing most of the hands-on work.
