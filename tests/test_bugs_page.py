"""The Bugs & spec decisions page. Run: python3 -m unittest discover -s tests -v"""

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "manager"))
sys.path.insert(0, HERE)

import config                            # noqa: E402
import pipeline                          # noqa: E402
import triageview                        # noqa: E402
import web                               # noqa: E402
from state import State                  # noqa: E402
from test_continue import make_project   # noqa: E402

ERR = {"F1": "address mismatch on the fetch port", "F2": "second write is dropped by the queue",
       "F3": "HOST_ERR rose too early", "F4": "assertion R11 fired inside the block",
       "F5": "halt cause is wrong <after> STEP"}


def failure(fid, seed="1"):
    return {"id": fid, "test": "t_" + fid.lower(), "seed": seed, "first_error": ERR[fid], "log": "",
            "also_seen_in": ["t_x:7"]}


def verdict(fid, kind, **more):
    v = dict.fromkeys(("title", "first_error", "expected", "observed", "spec_ref", "evidence", "why_not_env",
                       "repro", "owner_role", "next_step"), "")
    return dict(v, failure_id=fid, verdict=kind, confidence="high", al_ids=[], title=f"{fid} title", **more)


class BugsPageTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="vai_bugs_")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        make_project(self.root)
        self.project = config.Project(self.root)
        self.state = State(self.project)
        self.n = 0

    def log(self, role, label, **out):
        self.n += 1
        with open(self.project.vai_dir("logs", f"20261228_1000{self.n:02d}_{role}.json"), "w") as f:
            json.dump({"role": role, "label": label, "result": {"structured_output": out}}, f)

    def ask(self, text, ref, role="failure_analyst", **more):
        return self.state.add_question(role, dict(
            {"question": text, "spec_ref": ref, "where": ref, "blocking": True, "assumption": "",
             "options": ["sum", "concatenation"], "recommended": "sum"}, **more))

    def triaged(self):
        self.q1 = self.ask("Is the address a sum or a concatenation?", "MAS 4.1")
        self.q2 = self.ask("When may HOST_ERR rise?", "MAS 5.2", role="al_author")
        self.log("debug_runner", "debug:1", status="failures_found", failures=[failure(f) for f in ERR])
        self.log("failure_analyst", "debug:triage1", spec_questions=[], verdicts=[
            dict(verdict("F1", "spec_ambiguity", spec_question="Is the address a sum or a concatenation?"),
                 expected="base + offset", observed="{base, offset}"),
            verdict("F2", "dut_bug"),
            dict(verdict("F3", "spec_ambiguity"), next_step="decide Q2 first"),   # an older log: no spec_question
            dict(verdict("F4", "needs_more_info"), next_step="run t_f4 with UVM_HIGH")])
        self.log("failure_reviewer", "debug:challenge1", results=[
            {"failure_id": "F2", "upheld": True, "reason": "legal stimulus", "alternative_cause": ""}])
        pipeline.add_bug(self.project, self.state, "debug", failure("F2"), verdict("F2", "dut_bug"), "ok", False)

    def row(self, page, fid):
        return page.split(f"<span class='id'>{fid}</span></td>", 1)[1].split("</tr>", 1)[0]

    def test_every_group_with_verdict_and_meaning(self):
        self.triaged()
        page = web.bugs_page(self.state, self.project)
        self.assertIn("1 RTL bug · 2 spec unclear · 1 needs more info · 1 not yet sorted", page)
        self.assertIn("href='#B1'", self.row(page, "F2"))
        self.assertIn("href='#dec-Q1'>Q1</a> · waits for your answer", self.row(page, "F1"))
        self.assertIn("href='#dec-Q2'", self.row(page, "F3"))
        self.assertIn("run t_f4 with UVM_HIGH", self.row(page, "F4"))
        self.assertIn("Not yet sorted", self.row(page, "F5"))
        self.assertIn("wrong &lt;after&gt; STEP", page)

    def test_decisions_can_be_answered_there(self):
        self.triaged()
        part = web.bugs_page(self.state, self.project).split("id='decisions'", 1)[1]
        self.assertEqual(part.count('action="/answer"'), 2)
        self.assertIn("{base, offset}", part)
        self.q1["answer"] = "concatenation"
        page = web.bugs_page(self.state, self.project)
        self.assertIn("decided: concatenation", self.row(page, "F1"))
        self.assertIn("Decided (1)", page)
        self.q2.update(answer="next cycle", self_answered=True)
        self.assertIn("the team chose, please check: next cycle", self.row(
            web.bugs_page(self.state, self.project), "F3"))

    def test_next_run_keeps_the_verdict_under_a_new_id(self):
        self.triaged()
        self.log("debug_runner", "debug:2", status="failures_found", failures=[dict(failure("F1", "9"), id="F7")])
        self.log("debug_runner", "closure:1", status="clean", failures=[])     # a coverage run is not a debug run
        self.log("debug_runner", "debug:3", status="blocked", failures=[])
        current, earlier = triageview.groups(self.project, self.state)
        self.assertEqual([(g["id"], g["kind"]) for g in current], [("F7", "spec_ambiguity")])
        self.assertEqual({g["id"] for g in earlier}, {"F2", "F3", "F4", "F5"})

    def test_claim_the_reviewer_refused(self):
        self.triaged()
        self.log("debug_runner", "debug:2", status="failures_found", failures=[failure("F5")])
        self.log("failure_analyst", "debug:triage2", spec_questions=[], verdicts=[verdict("F5", "dut_bug")])
        self.log("failure_reviewer", "debug:challenge2", results=[
            {"failure_id": "F5", "upheld": False, "reason": "r", "alternative_cause": "model is late"}])
        self.assertIn("does not agree: model is late", self.row(web.bugs_page(self.state, self.project), "F5"))

    def test_empty_and_static(self):
        self.assertIn("No RTL bugs", web.bugs_page(self.state, self.project))
        self.triaged()
        web.write_static(self.project, self.state)
        with open(self.project.path("vai_dashboard.html")) as f:
            part = f.read().split("<section id='bugs'", 1)[1].split("</section>", 1)[0]
        self.assertIn("vmanager.py answer Q1", part)
        self.assertNotIn("<form", part)


if __name__ == "__main__":
    unittest.main()
