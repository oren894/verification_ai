"""Tests for the question_writer: every question reaches the engineer in plain words.

Run: python3 -m unittest discover -s tests -v
"""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "manager"))
sys.path.insert(0, HERE)

import pipeline                     # noqa: E402
from test_continue import Base, make_project  # noqa: E402


def spec_project(root, **writer):
    make_project(root)
    path = os.path.join(root, "vai.json")
    with open(path) as f:
        cfg = json.load(f)
    cfg["rules"]["spec_analysis"] = {"self_answer": False}
    if writer:
        cfg["rules"]["question_writer"] = writer
    with open(path, "w") as f:
        json.dump(cfg, f)


class QuestionWriterTests(Base):
    def state(self):
        with open(os.path.join(self.proj, ".vai", "state.json")) as f:
            return json.load(f)

    def doc(self):
        with open(os.path.join(self.proj, "docs", "spec_questions.md")) as f:
            return f.read()

    def test_questions_reach_the_engineer_explained(self):
        spec_project(self.proj)
        self.vm("rules", "confirm", check=True)
        r = self.vm("run", "--until", "spec")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        qs = self.state()["questions"]
        self.assertEqual(len(qs), 3)
        self.assertTrue(all(q.get("clear") for q in qs), "every question explained before the pause")
        self.assertIn("question_writer questions", " ".join(self.calls()))
        # options keep their order and meaning; the recommendation points to the analyst's
        q1 = [q for q in qs if q["question"].startswith("FULL")][0]
        self.assertEqual(q1["options"], ["drop, no ERR", "drop and set ERR", "overwrite oldest"])
        self.assertEqual(q1["clear"]["recommended_option"], 2)
        doc = self.doc()
        self.assertIn("**In plain words:** In plain words, FULL&&wr_en: drop or ERR? (explained)", doc)
        self.assertIn("**plain drop and set ERR** **(recommended)**", doc)
        self.assertIn("*For verification:* we check drop and set ERR", doc)
        self.assertIn("Original question (spec_analyst): FULL&&wr_en: drop or ERR?", doc)
        self.assertIn("**Example:** cycle 1: CNT=255", doc)
        self.assertIn("`CNT`: the count register", doc)
        # the CLI shows the plain version
        st = self.vm("status").stdout
        self.assertIn(f"Plain title {q1['id']}: In plain words, FULL&&wr_en", st)
        self.assertIn("2. plain drop and set ERR — the design does drop and set ERR   <- recommended", st)
        # the dashboard card
        import config
        import state as state_mod
        import web
        proj = config.Project(self.proj)
        card = web.question_card(state_mod.State(proj).find("questions", q1["id"]))
        self.assertIn("In plain words, FULL&amp;&amp;wr_en", card)
        self.assertIn("For verification: we check drop and set ERR", card)
        self.assertIn("value='2' checked", card)
        self.assertIn("Original question from spec_analyst", card)
        # answering by option number records the original option
        self.vm("answer", q1["id"], "2", check=True)
        q1 = [q for q in self.state()["questions"] if q["id"] == q1["id"]][0]
        self.assertEqual(q1["answer"], "drop and set ERR")
        self.assertIn("**Answer:** drop and set ERR", self.doc())

    def test_writer_failure_does_not_stop_the_run(self):
        spec_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_CLARIFY_FAIL"] = "1"
        r = self.vm("run", "--until", "spec")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)    # paused on the questions, not an error
        qs = self.state()["questions"]
        self.assertTrue(all(q.get("clear_failed") and not q.get("clear") for q in qs))
        self.assertIn("Original question (spec_analyst): CNT rst val?", self.doc())
        self.assertIn("1. 0", self.doc())

    def test_wrong_option_count_keeps_the_options(self):
        spec_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_CLARIFY_SHORT"] = "1"
        self.vm("run", "--until", "spec")
        q1 = [q for q in self.state()["questions"] if q["question"].startswith("FULL")][0]
        self.assertEqual(q1["options"], ["drop, no ERR", "drop and set ERR", "overwrite oldest"])
        self.assertEqual(q1["clear"]["options"], [], "explanations of the wrong options are not used")
        self.assertTrue(q1["clear"]["plain_question"])

    def test_writer_off(self):
        spec_project(self.proj, enabled=False)
        self.vm("rules", "confirm", check=True)
        self.vm("run", "--until", "spec")
        self.assertNotIn("question_writer", " ".join(self.calls()))
        self.assertIn("— FULL&&wr_en: drop or ERR?", self.doc())

    def test_self_answered_are_explained_too(self):
        make_project(self.proj)
        path = os.path.join(self.proj, "vai.json")
        with open(path) as f:
            cfg = json.load(f)
        cfg["rules"]["spec_analysis"] = {"self_answer": True}
        with open(path, "w") as f:
            json.dump(cfg, f)
        self.vm("rules", "confirm", check=True)
        self.vm("run", "--until", "spec")
        qs = self.state()["questions"]
        self.assertTrue(qs and all(q.get("clear") and q.get("self_answered") for q in qs))
        self.assertIn("decided by spec_analyst, not yet confirmed by you", self.doc())


class ClearFromTests(unittest.TestCase):
    def c(self, opts, rec=1):
        return {"title": "t", "plain_question": "p", "options": [
            {"text": o, "meaning": "m", "consequence": "c"} for o in opts], "recommended_option": rec}

    def test_question_without_options_gets_the_writers(self):
        q = {"question": "reset value?", "assumption": "0"}
        clear = pipeline._clear_from(q, self.c(["0", "keep"], rec=1))
        self.assertEqual(q["options"], ["0", "keep"])
        self.assertEqual(q["recommended"], "0")
        self.assertEqual(clear["recommended_option"], 1)

    def test_extra_option_is_appended(self):
        q = {"question": "x", "options": ["a", "b"], "recommended": "b"}
        clear = pipeline._clear_from(q, self.c(["A", "B", "C new"], rec=1))
        self.assertEqual(q["options"], ["a", "b", "C new"])
        self.assertEqual(clear["recommended_option"], 2, "the asking agent's recommendation stays")


if __name__ == "__main__":
    unittest.main()
