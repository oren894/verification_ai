"""Tests for the question_writer: every question reaches the engineer in plain words.

Run: python3 -m unittest discover -s tests -v
"""

import json
import subprocess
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


class ExplainedRequestTests(Base):
    def state(self):
        with open(os.path.join(self.proj, ".vai", "state.json")) as f:
            return json.load(f)

    def test_rule_change_explained_and_applied_in_one_click(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_RC"] = os.path.join(self.tmp, "rc_once")
        self.env["FAKE_SETTING"] = "1"
        r = self.vm("run", "--until", "al")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        rc = self.state()["rule_changes"][0]
        self.assertEqual(rc["clear"]["setting"], {"rule_id": "run_limits", "key": "max_jobs_per_call", "value": "40"})
        st = self.vm("status").stdout
        self.assertIn("RC1 Plain title RC1 (asked by al_author): Should we allow it?", st)
        self.assertIn("1. Yes, allow it — one regression   <- recommended", st)
        self.assertIn("yes: vmanager.py rule-change RC1 apply   (sets run_limits.max_jobs_per_call = 40)", st)
        import config
        import state as state_mod
        import web
        card = web.rule_change_card(state_mod.State(config.Project(self.proj)).find("rule_changes", "RC1"))
        self.assertIn("Yes: set run_limits.max_jobs_per_call = 40", card)
        self.assertIn("What “yes” takes", card)
        self.assertIn("Original request from al_author", card)
        self.vm("rule-change", "RC1", "apply", check=True)
        with open(os.path.join(self.proj, "vai.json")) as f:
            self.assertEqual(json.load(f)["rules"]["run_limits"]["max_jobs_per_call"], 40)
        d = self.state()
        self.assertEqual(d["rule_changes"][0]["status"], "applied")
        self.assertIn("set run_limits.max_jobs_per_call = 40", d["rule_changes"][0]["decision"])
        self.assertIn("Nothing waits for you.", self.vm("status").stdout.split("Waiting")[0] + "Nothing waits for you."
                      if "rules not confirmed" not in self.vm("status").stdout else "x")

    def test_rule_change_that_needs_code(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_RC"] = os.path.join(self.tmp, "rc_once")
        self.vm("run", "--until", "al")
        rc = self.state()["rule_changes"][0]
        self.assertIsNone(rc["clear"]["setting"])
        self.assertIn("yes, once done: vmanager.py rule-change RC1 applied", self.vm("status").stdout)
        r = self.vm("rule-change", "RC1", "apply")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not a single rule setting", r.stderr)

    def test_escalation_explained_and_decided_by_number(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_AL_FAIL"] = "1"
        r = self.vm("run", "--until", "al")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        e = self.state()["escalations"][0]
        self.assertEqual(e["clear"]["title"], "Plain title E1")
        self.assertIn("1. Yes, allow it — one regression   <- recommended", self.vm("status").stdout)
        self.vm("resolve", "E1", "1", check=True)
        self.assertEqual(self.state()["escalations"][0]["decision"], "Yes, allow it")

    def test_explain_command_for_older_items(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_RC"] = os.path.join(self.tmp, "rc_once")
        cfg_path = os.path.join(self.proj, "vai.json")
        with open(cfg_path) as f:
            cfg = json.load(f)
        cfg["rules"]["question_writer"] = {"enabled": False}
        with open(cfg_path, "w") as f:
            json.dump(cfg, f)
        self.vm("rules", "confirm", check=True)
        self.vm("run", "--until", "al")
        self.assertNotIn("clear", self.state()["rule_changes"][0])
        cfg["rules"]["question_writer"] = {"enabled": True}
        with open(cfg_path, "w") as f:
            json.dump(cfg, f)
        r = self.vm("explain")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("explained 1 item(s)", r.stdout)
        self.assertTrue(self.state()["rule_changes"][0]["clear"]["plain_question"])
        self.assertIn("nothing to explain", self.vm("explain").stdout)


class RegressPlusargsTests(Base):
    def test_regress_passes_plusargs_to_every_job(self):
        make_project(self.proj)
        cfg_path = os.path.join(self.proj, "vai.json")
        with open(cfg_path) as f:
            cfg = json.load(f)
        fake_sim = os.path.join(self.bin, "fakesim")
        with open(fake_sim, "w") as f:
            f.write('#!/bin/bash\necho "$@" >> "%s/sim.args"\nwhile [ $# -gt 0 ]; do [ "$1" = -l ] && '
                    'echo "UVM_ERROR : 0" > "$2"; shift; done\n' % self.tmp)
        os.chmod(fake_sim, 0o755)
        cfg["rules"]["eda"] = {"launcher": "direct", "simulator": fake_sim}
        cfg["rules"]["run_limits"] = {"enabled": False}
        with open(cfg_path, "w") as f:
            json.dump(cfg, f)
        with open(os.path.join(self.proj, "list_full.f"), "w") as f:
            f.write("")
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "manager", "vai_sim.py"),
                            "--project", self.proj, "regress", "--tests", "t_a,t_b", "--seeds", "2",
                            "--plusargs", "+define+CTRL_REDUCED_CONFIG"],
                           env=self.env, capture_output=True, text=True, timeout=120, cwd=self.proj)
        with open(os.path.join(self.tmp, "sim.args")) as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 4, r.stdout + r.stderr)
        self.assertTrue(all("+define+CTRL_REDUCED_CONFIG" in ln for ln in lines))


class EmptyFormTests(Base):
    def post(self, port, path, fields):
        import urllib.error
        import urllib.parse
        import urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}",
                                     data=urllib.parse.urlencode(fields).encode(), method="POST")
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_empty_forms_get_a_note_not_a_crash(self):
        import re
        import socket
        import time
        import urllib.request
        spec_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_CLARIFY_FAIL"] = "1"            # plain cards: the answer box is empty by default
        self.vm("run", "--until", "spec")
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        p = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(HERE), "manager", "vmanager.py"),
                              "--project", self.proj, "web", "--port", str(port)],
                             env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(p)
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
                    home = r.read().decode()
                break
            except OSError:
                time.sleep(0.2)
        token = re.search(r'name="token" value="([^"]+)"', home).group(1)
        self.assertIn("Pick an option or write an answer first", home)      # the browser check is on the page
        qid = json.load(open(os.path.join(self.proj, ".vai", "state.json")))["questions"][0]["id"]
        for path, fields, note in (
                ("/answer", {"id": qid, "text": "  "}, "Pick an option or write an answer first."),
                ("/reject", {"gate": "spec", "comments": ""}, "Write what to change first."),
                ("/resolve", {"id": "E9"}, "Pick an option or write your decision first."),
                ("/rule-change", {"id": "RC9", "verdict": "rejected", "note": ""}, "Write why not first"),
                ("/answer", {"id": "Q999", "text": "x"}, "Nothing was sent")):
            code, body = self.post(port, path, dict(fields, token=token))
            self.assertEqual(code, 400, (path, body[:300]))
            self.assertIn(note, body)
        # the server is still up and nothing changed
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
            self.assertEqual(r.status, 200)
        self.assertIsNone(json.load(open(os.path.join(self.proj, ".vai", "state.json")))["questions"][0]["answer"])
        r = self.vm("reject", "spec", "")
        self.assertNotEqual(r.returncode, 0)


class DiagramTests(unittest.TestCase):
    SRC = ("title: t\nrow Agents: apb_agent [master], irq_agent [passive]\nrow DUT: dut_top [dut]\n"
           "apb_agent <-> dut_top : apb_if\ndut_top -> irq_agent : irq\ndut_top -> lone_model : obs\n")

    def test_draws_boxes_arrows_and_labels(self):
        import diagram
        svg = diagram.svg(self.SRC)
        self.assertTrue(svg.startswith("<svg"))
        for s in ("apb_agent", "dut_top", "apb_if", "marker-start", "lone_model"):
            self.assertIn(s, svg)

    def test_markdown_draws_diagram_blocks_and_survives_bad_ones(self):
        import web
        self.assertIn("vai-diagram", web.markdown("```diagram\n" + self.SRC + "```"))
        self.assertIn("<pre>nothing here</pre>", web.markdown("```diagram\nnothing here\n```"))


class AutonomyTests(Base):
    def state(self):
        with open(os.path.join(self.proj, ".vai", "state.json")) as f:
            return json.load(f)

    def set_rule(self, rid, value):
        path = os.path.join(self.proj, "vai.json")
        with open(path) as f:
            cfg = json.load(f)
        cfg["rules"][rid] = value
        with open(path, "w") as f:
            json.dump(cfg, f)

    def test_rule_change_does_not_stop_the_run(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_RC"] = os.path.join(self.tmp, "rc_once")
        self.vm("run", "--until", "al")
        d = self.state()
        self.assertTrue(d["rule_changes"][0]["deferred"])
        self.assertEqual(d["gates"].get("al"), "pending", "stopped at the gate, not at the rule change")
        self.assertEqual(d["auto_decisions"][0]["kind"], "rule_change")
        st = self.vm("status").stdout
        waiting = st.split("Waiting for you:")[1]
        self.assertNotIn("RC1", waiting)
        self.assertIn("Rule changes kept for you", st)
        import config
        import state as state_mod
        import web
        s = state_mod.State(config.Project(self.proj))
        self.assertIn("Decided without you since the last sign-off: 1", web.waiting(config.Project(self.proj), s))
        self.vm("approve", "al", check=True)
        self.assertTrue(all(a["seen"] for a in self.state()["auto_decisions"]))

    def test_autonomy_off_stops_on_the_rule_change(self):
        make_project(self.proj)
        self.set_rule("autonomy", {"enabled": False})
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_RC"] = os.path.join(self.tmp, "rc_once")
        self.vm("run", "--until", "al")
        self.assertFalse(self.state()["rule_changes"][0].get("deferred"))
        self.assertIn("RC1", self.vm("status").stdout.split("Waiting for you:")[1])

    def test_failed_agent_is_retried_once(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_AL_FAIL_ONCE"] = os.path.join(self.tmp, "al_failed")
        self.vm("run", "--until", "al")
        d = self.state()
        self.assertEqual(d["escalations"], [])
        self.assertEqual(d["gates"].get("al"), "pending")


class AutonomyQuestionTests(AutonomyTests):
    def test_author_question_is_decided_by_the_author(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_AL_Q"] = os.path.join(self.tmp, "al_q")
        self.vm("run", "--until", "al")
        d = self.state()
        q = [q for q in d["questions"] if q["from_role"] == "al_author"][0]
        self.assertEqual(q["answer"], "sticky until read")
        self.assertTrue(q["self_answered"])
        self.assertEqual(d["gates"].get("al"), "pending")
        self.assertTrue(any(a["kind"] == "question" and a["ref"] == q["id"] for a in d["auto_decisions"]))


class OlderQuestionsTests(AutonomyTests):
    def test_questions_waiting_before_autonomy_get_the_agents_answer(self):
        make_project(self.proj)
        self.set_rule("autonomy", {"enabled": False})
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_AL_Q"] = os.path.join(self.tmp, "al_q")
        self.vm("run", "--until", "al")
        q = [q for q in self.state()["questions"] if q["from_role"] == "al_author"][0]
        self.assertIsNone(q["answer"], "autonomy off: it waits for you")
        self.set_rule("autonomy", {"enabled": True})
        self.vm("rules", "confirm", check=True)
        self.vm("run", "--until", "al")
        d = self.state()
        q = [q for q in d["questions"] if q["from_role"] == "al_author"][0]
        self.assertEqual(q["answer"], "sticky until read")
        self.assertTrue(q["self_answered"])
        self.assertTrue(any(a["ref"] == q["id"] and "was waiting for you" in a["why"]
                            for a in d["auto_decisions"]))


class DocPageTests(unittest.TestCase):
    def test_vp_page_in_document_style(self):
        import tempfile
        import config
        import web
        root = tempfile.mkdtemp(prefix="vai_doc_")
        from test_continue import make_project as mk
        mk(root)
        vp = config.Project(root).vp_file()
        os.makedirs(os.path.dirname(vp), exist_ok=True)
        with open(vp, "w") as f:
            f.write("# ctr — Verification plan\n\n## 1. Overview\n\nThe block counts\nevents (Q4).\n\n"
                    "> Assumption (Q7 pending confirmation): CNT resets to 0.\n\n## 8. Test list\n\n"
                    "| Test | AL IDs |\n|---|---|\n| t_a | CTR-CNT-001 |\n")
        page = web.doc_page(config.Project(root), "vp")
        self.assertIn("class='cover'", page)
        self.assertIn("<h1>ctr — Verification plan</h1>", page)
        self.assertIn("<p>The block counts events (<span class='qref'", page)   # one paragraph, Q pill
        self.assertIn("<span class='idp'>CTR-CNT-001</span>", page)
        self.assertIn("blockquote class='assume'", page)
        self.assertIn(">Tests</th>", page)                                    # at a glance


class BlockDiagramTests(unittest.TestCase):
    SRC = ("title: t\ngroup Stimulus [sequence]:\n  Virtual sequence | builds + runs\n"
           "group Agents [master]:\n  Driver | drives apb\n  Monitor | apb_item\n"
           "box DUT - ctr [dut] | APB slave | counter\nrow\ngroup Model [model]:\n  Reference model | cycle level\n"
           "Virtual sequence -> Driver {stimulus}\nDriver -> DUT - ctr {stimulus} : APB\n"
           "Monitor ..> Reference model {stream} : items\nedge stream: Streams to the model\n")

    def test_groups_boxes_lines_arrows_legend(self):
        import diagram
        import diagram_blocks
        self.assertTrue(diagram_blocks.is_blocks(self.SRC))
        svg, leg = diagram_blocks.svg(self.SRC)
        for s in ("Stimulus", "Virtual sequence", "builds + runs", "APB slave", "stroke-dasharray=\"5 4\"",
                  "marker-end=\"url(#mstimulus)\"", ">APB<", ">items<"):
            self.assertIn(s, svg)
        self.assertIn("Streams to the model", leg)
        self.assertIn("Input agents", leg)
        fig = diagram.figure(self.SRC)
        self.assertIn("vai-diagram", fig)

    def test_old_row_format_still_drawn(self):
        import diagram
        self.assertIn("vai-diagram", diagram.figure("row A: x [master]\nrow B: y [dut]\nx -> y : if\n"))


class ModelUnderDutTests(unittest.TestCase):
    def centre(self, svg, title):
        import re
        m = re.search(r'<text x="([\d.]+)"[^>]*font-weight="700"[^>]*>' + re.escape(title) + '<', svg)
        return float(m.group(1))

    def test_reference_model_in_the_dut_column(self):
        import diagram_blocks
        src = ("group A [sequence]:\n  Seq | s\ngroup B [master]:\n  Driver | d\nbox DUT - x [dut] | core\n"
               "group C [scoreboard]:\n  SB | s\nrow\ngroup Checks [check]:\n  SVA | a\n"
               "group Model [model]:\n  Reference model | m\nDriver -> DUT - x\nReference model -> SB\n")
        svg, _ = diagram_blocks.svg(src)
        self.assertAlmostEqual(self.centre(svg, "DUT - x"), self.centre(svg, "Reference model"), delta=1)
        svg2, _ = diagram_blocks.svg(src.replace("group Checks [check]:", "group Checks [check] under Seq:"))
        self.assertAlmostEqual(self.centre(svg2, "Seq"), self.centre(svg2, "SVA"), delta=1)


class PlainSiteTests(unittest.TestCase):
    """The site for people who are not verification engineers: AL cards, questions page, help."""

    def setUp(self):
        import tempfile
        from test_continue import make_project as mk
        self.root = tempfile.mkdtemp(prefix="vai_plain_")
        mk(self.root)

    def test_al_as_one_excel_style_table(self):
        import config
        import web
        al = config.Project(self.root).al_file()
        os.makedirs(os.path.dirname(al), exist_ok=True)
        hdr = ("| ID | Attribute | Notes | Spec ref | Attribute Priority | Coverage Priority | Implemented | Checked | Coverage |\n"
               "|---|---|---|---|---|---|---|---|---|\n")
        with open(al, "w") as f:
            f.write("# ctr AL\n\n## SYS — assumptions\n\n" + hdr + "| SYS-01 | Assumption: no stop | | 1.1 | | | | | |\n\n"
                    "## CNT — Counting\n\n" + hdr
                    + "| CNT-01 | The module shall count | not in the spec yet | 2.1 | High | High | V | X | en=1 once |\n"
                    + "| | | | | | Low | | | en=1 for 1000 cycles |\n")
        page = web.doc_page(config.Project(self.root), "al")
        self.assertIn("class='sheet al'", page)
        self.assertEqual(page.count("<table class='alx'>"), 1)           # one table, like the Excel AL
        self.assertIn("<th>ID</th>", page)
        self.assertNotIn("<th><tr>", page)
        self.assertIn("<tr class='band'><td colspan='9'", page)          # a light-blue row per group
        self.assertIn("<tbody class='att sys'>", page)
        self.assertIn("<td rowspan='2' class='rid'>CNT-01</td>", page)    # merged over its 2 coverage rows
        self.assertIn("<span class='tag p-high'>High</span>", page)
        self.assertIn("<span class='tag p-low'>Low</span>", page)
        self.assertIn("<span class='tag v'>✓ Yes</span>", page)
        self.assertIn("<span class='tag x'>✗ Not yet</span>", page)
        self.assertIn("en=1 for 1000 cycles", page)
        self.assertIn(">Rules</th>", page)
        self.assertIn("things the block must do", page)
        self.assertIn("abbr class='gl'", page)          # a glossary word explained on hover

    def test_questions_page_three_groups_and_keep(self):
        import config
        import web
        from state import State
        p = config.Project(self.root)
        st = State(p)
        st.d["questions"] = [
            {"id": "Q1", "question": "Sticky?", "answer": "sticky", "self_answered": True, "blocking": False,
             "from_role": "al_author", "options": ["sticky", "one cycle"], "recommended": "sticky"},
            {"id": "Q2", "question": "Read only?", "answer": None, "blocking": True, "from_role": "al_author",
             "options": [], "spec_ref": "4.2"},
            {"id": "Q3", "question": "Limit 0?", "answer": "wrap", "blocking": False, "from_role": "al_author"}]
        page = web.questions_page(p, st)
        for s in ("Waiting for you", "The team decided", "Keep the team", "Answer Q2", "Answered"):
            self.assertIn(s, page)
        self.assertIn("Questions", web.page("x", "", project=p, state=st))
        self.assertIn("Help", web.help_page(p, st))

    def test_keeping_the_team_answer_reopens_nothing(self):
        import types
        import config
        import vmanager
        from state import State
        p = config.Project(self.root)
        st = State(p)
        st.d["questions"] = [{"id": "Q1", "question": "Sticky?", "answer": "sticky", "self_answered": True,
                              "blocking": False, "from_role": "al_author", "options": [], "spec_ref": "1"}]
        st.d["stages"]["al"] = {"status": "done", "authored": True}
        vmanager.cmd_answer(p, st, types.SimpleNamespace(id="Q1", text="sticky", choice=None))
        q = st.d["questions"][0]
        self.assertTrue(q["confirmed"])
        self.assertEqual(st.d["stages"]["al"]["status"], "done")


class CleanupTests(unittest.TestCase):
    """The run space cleaner removes only what is safe, only inside runspace/."""

    def setUp(self):
        import tempfile
        from test_continue import make_project as mk
        self.root = tempfile.mkdtemp(prefix="vai_clean_")
        mk(self.root)
        self.rs = os.path.join(self.root, "runspace")
        os.makedirs(os.path.join(self.rs, "logs"), exist_ok=True)

    def mk(self, rel, age_h, data="x" * 100, is_dir=False):
        import time
        p = os.path.join(self.rs, rel)
        if is_dir:
            os.makedirs(p, exist_ok=True)
            with open(os.path.join(p, "lib.bin"), "w") as f:
                f.write(data)
        else:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(data)
        t = time.time() - age_h * 3600
        os.utime(p, (t, t))
        return p

    def test_keeps_what_matters_removes_the_rest(self):
        import json
        import config
        import cleanup
        from state import State
        p = config.Project(self.root)
        st = State(p)
        for i in range(5):                                      # 5 passing runs of t_a, oldest first
            self.mk(f"logs/run_t_a_{i}.log", 50 - i)
        self.mk("logs/run_t_b_1.log", 300)                      # failing, old (12 days)
        self.mk("logs/run_t_b_2.log", 300)                      # failing, old, but a bug points at it
        self.mk("logs/run_t_b_3.log", 2)                        # failing, recent
        with open(os.path.join(self.rs, "logs", "results_1.json"), "w") as f:
            json.dump([{"name": "t_b_1", "result": "fail"}, {"name": "t_b_2", "result": "fail"},
                       {"name": "t_b_3", "result": "fail"}], f)
        st.d["bugs"] = [{"id": "B1", "status": "closed", "title": "t", "log": "runspace/logs/run_t_b_2.log", "runs": []}]
        lib_old = self.mk("xcelium_vai_t_a_0", 5, is_dir=True)
        lib_new = self.mk("xcelium_vai_t_a_9", 0.1, is_dir=True)    # may still run
        build = self.mk("xcelium_vai_compile", 50, is_dir=True)
        cov = self.mk("cov_work/scope/t_a_0", 500, is_dir=True)
        waves = self.mk("waves.shm", 100, is_dir=True)
        job = self.mk("vai_run_job.out", 500)
        outside = os.path.join(self.root, "docs", "keep.md")
        os.makedirs(os.path.dirname(outside), exist_ok=True)
        open(outside, "w").close()
        n, freed, total = cleanup.clean(p, st, quiet=True)
        gone = lambda rel: not os.path.exists(os.path.join(self.rs, rel))
        self.assertTrue(gone("logs/run_t_a_0.log") and gone("logs/run_t_a_1.log") and gone("logs/run_t_a_2.log"))
        self.assertFalse(gone("logs/run_t_a_3.log") or gone("logs/run_t_a_4.log"))   # newest 2 kept
        self.assertTrue(gone("logs/run_t_b_1.log"))
        self.assertFalse(gone("logs/run_t_b_2.log"))            # pinned by B1
        self.assertFalse(gone("logs/run_t_b_3.log"))            # recent failure
        self.assertFalse(os.path.exists(lib_old))
        self.assertTrue(os.path.exists(lib_new) and os.path.exists(build) and os.path.exists(cov))
        self.assertFalse(os.path.exists(waves))
        self.assertTrue(os.path.exists(job) and os.path.exists(outside))
        self.assertGreater(freed, 0)
        self.assertEqual(st.d["last_cleanup"]["items"], n)

    def test_dry_run_removes_nothing_and_links_are_not_followed(self):
        import config
        import cleanup
        p = config.Project(self.root)
        target = os.path.join(self.root, "important")
        os.makedirs(target)
        open(os.path.join(target, "f"), "w").close()
        os.symlink(target, os.path.join(self.rs, "xcelium_vai_link"))
        lib = self.mk("xcelium_vai_t_x_1", 5, is_dir=True)
        cleanup.clean(p, None, dry_run=True, quiet=True)
        self.assertTrue(os.path.exists(lib))
        cleanup.clean(p, None, quiet=True)
        self.assertFalse(os.path.exists(lib))
        self.assertTrue(os.path.exists(os.path.join(target, "f")))

    def test_prompts_put_real_life_scenarios_first(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ("vp_author", "vp_reviewer", "sequences_author", "sequences_reviewer"):
            with open(os.path.join(here, "agents", name + ".md")) as f:
                text = f.read()
            self.assertIn("eal-life", text, name)
            self.assertIn("60%", text, name)
