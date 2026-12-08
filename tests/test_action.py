"""Event handling tests. The model and the GitHub API are stubbed. Run: python -m unittest discover tests"""
import json
import os
import tempfile
import unittest
from unittest import mock

from sure_label import action
from sure_label.core import Verdict

CFG = {"labels": {"bug": "A bug.", "enhancement": "A feature request."},
       "threshold": 0.7, "unsure_label": "needs-triage"}


def event(act, labels=(), changes=None):
    e = {"action": act, "issue": {"number": 7, "title": "Crash on start", "body": "Traceback ...",
                                  "labels": [{"name": l} for l in labels]}}
    if changes is not None:
        e["changes"] = changes
    return e


def verdict(conf):
    return Verdict("bug", conf, {"bug": 0.8, "enhancement": 0.2}, conf >= 0.7, 1.0)


class ShouldRun(unittest.TestCase):
    def test_opened(self):
        self.assertTrue(action.should_run(event("opened"), CFG)[0])

    def test_opened_already_labelled(self):
        self.assertFalse(action.should_run(event("opened", ["bug"]), CFG)[0])

    def test_edited_unsure_body_changed(self):
        self.assertTrue(action.should_run(event("edited", ["needs-triage"], {"body": {"from": "x"}}), CFG)[0])

    def test_edited_without_unsure_label(self):
        self.assertFalse(action.should_run(event("edited", [], {"body": {"from": "x"}}), CFG)[0])

    def test_edited_only_other_fields(self):
        self.assertFalse(action.should_run(event("edited", ["needs-triage"], {"milestone": {}}), CFG)[0])

    def test_edited_after_human_labelled(self):
        self.assertFalse(action.should_run(event("edited", ["needs-triage", "bug"], {"title": {}}), CFG)[0])

    def test_other_action(self):
        self.assertFalse(action.should_run(event("labeled"), CFG)[0])


class Main(unittest.TestCase):
    def run_main(self, ev, conf, argv=()):
        d = tempfile.mkdtemp()
        paths = {k: os.path.join(d, k) for k in ("event.json", "cfg.json", "out", "summary")}
        json.dump(ev, open(paths["event.json"], "w"))
        json.dump(CFG, open(paths["cfg.json"], "w"))
        env = {"GITHUB_EVENT_PATH": paths["event.json"], "SURE_LABEL_CONFIG": paths["cfg.json"],
               "GITHUB_OUTPUT": paths["out"], "GITHUB_STEP_SUMMARY": paths["summary"],
               "GITHUB_REPOSITORY": "o/r", "GITHUB_TOKEN": "t"}
        calls = []
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(action, "classify", return_value=verdict(conf)) as cl, \
                mock.patch.object(action, "gh", side_effect=lambda *a: calls.append(a)):
            action.main(list(argv))
        out = open(paths["out"]).read() if os.path.exists(paths["out"]) else ""
        return calls, cl.call_count, out

    def test_opened_sure_applies_label(self):
        calls, n, _ = self.run_main(event("opened"), 0.9)
        self.assertEqual(calls, [("POST", "/repos/o/r/issues/7/labels", {"labels": ["bug"]})])

    def test_opened_unsure_applies_unsure_label(self):
        calls, n, _ = self.run_main(event("opened"), 0.3)
        self.assertEqual(calls, [("POST", "/repos/o/r/issues/7/labels", {"labels": ["needs-triage"]})])

    def test_edited_now_sure_swaps(self):
        calls, n, _ = self.run_main(event("edited", ["needs-triage"], {"body": {}}), 0.9)
        self.assertEqual(calls, [("DELETE", "/repos/o/r/issues/7/labels/needs-triage"),
                                 ("POST", "/repos/o/r/issues/7/labels", {"labels": ["bug"]})])

    def test_edited_still_unsure_leaves_alone(self):
        calls, n, _ = self.run_main(event("edited", ["needs-triage"], {"body": {}}), 0.3)
        self.assertEqual((calls, n), ([], 1))

    def test_skip_never_calls_model(self):
        calls, n, _ = self.run_main(event("edited", [], {"body": {}}), 0.9)
        self.assertEqual((calls, n), ([], 0))

    def test_check_mode_writes_output_only(self):
        calls, n, out = self.run_main(event("opened", ["bug"]), 0.9, ["--check"])
        self.assertEqual((calls, n, out), ([], 0, "run=false\n"))
        calls, n, out = self.run_main(event("opened"), 0.9, ["--check"])
        self.assertEqual((calls, n, out), ([], 0, "run=true\n"))

    def test_label_with_space_is_url_encoded(self):
        cfg = dict(CFG, unsure_label="Needs Triage")
        with mock.patch.dict(CFG, cfg):
            calls, n, _ = self.run_main(event("edited", ["Needs Triage"], {"title": {}}), 0.9)
        self.assertEqual(calls[0], ("DELETE", "/repos/o/r/issues/7/labels/Needs%20Triage"))


if __name__ == "__main__":
    unittest.main()
