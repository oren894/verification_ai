"""vai_sim coverage: launching imc, its errors, merging per configuration, and the debug stage's check.

Run: python3 -m unittest discover -s tests -v"""

import json
import os
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "manager"))
sys.path.insert(0, HERE)

import config                            # noqa: E402
import imc_report                        # noqa: E402
import pipeline                          # noqa: E402
import vai_sim                           # noqa: E402
import web                               # noqa: E402
from state import State                  # noqa: E402
from test_continue import Base, make_project  # noqa: E402

# Like the lab's wrapper: names the job after the program and refuses a "/".
QRUN = """#!/bin/bash
while [ "${1:0:1}" = - ]; do shift 2; done
echo "$PATH" > "$FAKE_DIR/qrun.path"; echo "$@" >> "$FAKE_DIR/qrun.args"
case "$1" in */*) echo "ERROR! argument to -N option must not contain /"; exit 1;; esac
command -v "$1" >/dev/null || { echo "$1: command not found"; exit 1; }
"$@"; echo "Your job 42 (\\"$1\\") has been submitted"
"""
# Like imc: -exec and -batch exclude each other.
IMC = """#!/usr/bin/env python3
import re, sys
a = sys.argv[1:]
if "-batch" in a and "-exec" in a:
    sys.exit("usage: imc [-batch | -gui | -exec cmd-file | -execcmd cmd]")
tcl = open(a[a.index("-exec") + 1]).read()
open(a[a.index("-logfile") + 1], "w").write("Total items not merged: 0\\n")
runs = re.search(r"merge (.*) -out", tcl).group(1).split()
for out in re.findall(r"^report .*-out (\\S+)", tcl, re.M):
    open(out, "w").write("coverage_subscriber 99.61% / 99.74% (3519/3528)\\n" + "# " + " ".join(runs) + "\\n")
"""


class CoverageRunTests(Base):
    def setUp(self):
        super().setUp()
        make_project(self.proj)
        self.imc_dir = os.path.join(self.tmp, "vmanager", "bin")
        os.makedirs(self.imc_dir)
        self.imc = self.script(os.path.join(self.imc_dir, "imc"), IMC)
        self.qrun = self.script(os.path.join(self.bin, "qrun"), QRUN)
        self.script(os.path.join(self.bin, "qstat"), "#!/bin/bash\nexit 1\n")
        env = mock.patch.dict(os.environ, {"FAKE_DIR": self.tmp, "PATH": self.env["PATH"]})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.reset)
        self.reset()
        self.eda(launcher="qrun", qrun_path=self.qrun, imc=self.imc)

    def reset(self):
        vai_sim.JOBS.update(count=0, refused="", error="", runs=[])
        vai_sim.REPORTS.clear()

    def script(self, path, text):
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)
        return path

    def eda(self, **settings):
        path = os.path.join(self.proj, "vai.json")
        with open(path) as f:
            cfg = json.load(f)
        cfg["rules"].setdefault("eda", {}).update(settings)
        with open(path, "w") as f:
            json.dump(cfg, f)
        self.project = config.Project(self.proj)

    def cov_run(self, name):
        path = os.path.join(self.proj, "runspace", "cov_work", "scope", name)
        os.makedirs(path)
        return path

    def journal(self, **call):
        with open(self.project.vai_dir("sim_calls.jsonl"), "a") as f:
            f.write(json.dumps(dict({"rc": 0, "start": time.time(), "end": time.time(), "args": [],
                                     "reports": {}}, **call)) + "\n")

    def calls(self):
        with open(self.project.path(".vai", "sim_calls.jsonl")) as f:
            return [json.loads(x) for x in f]

    def coverage(self):
        self.reset()
        return vai_sim._main_journaled(["--project", self.proj, "coverage"])

    def read(self, *parts):
        with open(os.path.join(*parts)) as f:
            return f.read()

    # ---- launching ----------------------------------------------------------
    def test_absolute_tool_reaches_qrun_by_its_bare_name(self):
        for key in ("imc", "simulator"):
            self.eda(simulator=self.imc)
            log = os.path.join(self.tmp, "x.log")
            tcl = self.script(os.path.join(self.tmp, "x.tcl"), "merge a -out m\n")
            job = vai_sim.Job("j", ["-exec", tcl, "-logfile", log], log, tool=self.imc if key == "imc" else None)
            vai_sim.launch(self.project, self.tmp, job)
            self.assertEqual(job.job_id, "42", job.launch_out)
            self.assertEqual(self.read(self.tmp, "qrun.args").splitlines()[-1].split()[0], "imc")
            self.assertEqual(self.read(self.tmp, "qrun.path").split(os.pathsep)[0], self.imc_dir)

    def test_a_bare_name_leaves_the_environment_alone(self):
        self.assertEqual(vai_sim.tool_command(self.project, "xrun"), ("xrun", None))

    def test_coverage_job_has_no_batch(self):
        part = vai_sim._coverage_job(self.project.rule("eda"), self.tmp_logs(), "s", "", ["r"])
        self.assertNotIn("-batch", part["job"].args)
        self.assertEqual(part["job"].args[0], "-exec")
        self.assertEqual(part["job"].tool, self.imc)

    def tmp_logs(self):
        os.makedirs(os.path.join(self.tmp, "logs"), exist_ok=True)
        return self.tmp

    # ---- the coverage call --------------------------------------------------
    def test_coverage_makes_a_report_the_manager_can_read(self):
        self.cov_run("t_a_1")
        self.assertEqual(self.coverage(), 0)
        self.assertIn("99.61%", self.read(self.proj, "vai_dashboard.html"))     # refreshed at once
        path, call = imc_report.latest_report(self.project)
        entry = imc_report.parse(self.read(path))[0]
        self.assertEqual((entry["name"], entry["percent"], entry["covered"], entry["total"]),
                         ("coverage_subscriber", 99.61, 3519, 3528))
        self.assertEqual(call["error"], "")

    def test_failed_launch_records_what_qrun_said(self):
        self.cov_run("t_a_1")
        self.script(self.qrun, "#!/bin/bash\necho 'ERROR! argument to -N option must not contain /' >&2\nexit 1\n")
        t = time.time()
        self.assertEqual(self.coverage(), 1)
        self.assertLess(time.time() - t, 30, "no wait for the log of a job that never started")
        self.assertIn("must not contain /", self.calls()[-1]["error"])
        self.assertEqual(self.calls()[-1]["reports"], {})
        state = State(self.project)
        self.assertIn("must not contain /", web.coverage_page(self.project, state))
        self.assertIn("The last coverage step failed", web.progress_page(self.project, state))
        self.assertIn("must not contain /", self.vm("status").stdout)

    def test_missing_launcher_is_an_error_not_a_crash(self):
        self.cov_run("t_a_1")
        self.eda(qrun_path="/no/such/qrun")
        self.assertEqual(self.coverage(), 1)
        self.assertIn("/no/such/qrun", self.calls()[-1]["error"])

    # ---- configurations -----------------------------------------------------
    def test_configurations_are_merged_apart(self):
        for name in ("t_a_1", "t_a_2", "t_b_3", "t_a_4"):
            self.cov_run(name)
        now = time.time()
        reduced = "+define+CTRL_REDUCED_CONFIG +verbose=1"
        self.journal(cmd="regress", args=["regress", "--tests", "t_a", "--coverage", "--plusargs", reduced],
                     runs=["t_a_2"])
        self.journal(cmd="regress", args=["regress", "--tests", "t_a", "--coverage", "--plusargs", "+verbose=1"],
                     runs=["t_a_1", "t_a_4"])
        # an entry from before runs were journaled: found by test and time
        self.journal(cmd="run", args=["run", "--test", "t_b", "--coverage", "--plusargs", reduced],
                     start=now - 5, end=now + 5)
        self.assertEqual(self.coverage(), 0)
        reports = self.calls()[-1]["reports"]
        main, other = self.read(reports["summary"]["path"]), self.read(reports["configs"][0]["path"])
        self.assertTrue("t_a_1" in main and "t_a_4" in main)
        self.assertFalse("t_a_2" in main or "t_b_3" in main)
        self.assertTrue("t_a_2" in other and "t_b_3" in other)
        self.assertEqual(reports["configs"][0]["config"], "+define+CTRL_REDUCED_CONFIG")
        self.assertIn("+define+CTRL_REDUCED_CONFIG", web.coverage_page(self.project, State(self.project)))

    # ---- the debug and closure stages ---------------------------------------
    def stage(self, run, during, **answer):
        state = State(self.project)

        def call(*_a, **_k):
            during()
            return dict({"status": "clean", "failures": [], "coverage_percent": None, "coverage_holes": [],
                         "al_coverage": []}, **answer)
        with mock.patch.object(pipeline, "call", call), mock.patch.object(pipeline, "check_pause"), \
                mock.patch.object(pipeline, "clarify_questions"):
            try:
                run(self.project, state)
            except pipeline.Paused as p:
                return state, str(p)
        return state, ""

    def test_debug_shows_a_failed_coverage_call(self):
        report = os.path.join(self.proj, "reports", "debug_1.md")
        os.makedirs(os.path.dirname(report))
        open(report, "w").close()

        def during():
            self.journal(cmd="regress")
            self.journal(cmd="coverage", rc=1, error="qrun said no")
        state, paused = self.stage(pipeline.debug_stage, during)
        self.assertEqual((state.stage("debug")["status"], paused), ("done", ""))      # debugging goes on
        self.assertIn("qrun said no", state.d["coverage_check"]["problem"])
        self.assertIn("qrun said no", self.read(report))

    def test_debug_shows_a_regression_without_coverage(self):
        state, _ = self.stage(pipeline.debug_stage, lambda: self.journal(cmd="regress"))
        self.assertIn("did not run `coverage`", state.d["coverage_check"]["problem"])
        self.assertIn("did not run `coverage`", web.coverage_page(self.project, state))

    def test_debug_without_a_regression_needs_no_coverage(self):
        state, _ = self.stage(pipeline.debug_stage, lambda: self.journal(cmd="run"))
        self.assertNotIn("coverage_check", state.d)

    def test_debug_percent_reaches_the_dashboard(self):
        self.cov_run("t_a_1")

        def during():
            self.journal(cmd="regress")
            self.coverage()
        state, _ = self.stage(pipeline.debug_stage, during, coverage_percent=99.61)
        self.assertEqual(state.d["coverage_check"]["problem"], "")
        self.assertIn("99.61%", web.coverage_page(self.project, state))
        self.assertIn("99.61%", web.progress_page(self.project, state))

    def test_debug_inside_closure_keeps_the_closure_record(self):
        self.cov_run("t_a_1")
        os.makedirs(os.path.dirname(self.project.al_file()), exist_ok=True)
        with open(self.project.al_file(), "w") as f:
            f.write("## A\n| ID | Attribute |\n|---|---|\n| CNT-01 | Counts |\n")
        state = State(self.project)
        held = state.stage("closure")
        t0 = time.time()
        self.coverage()
        pipeline.check_debug_coverage(self.project, state, "closure_debug", 1, {"coverage_percent": 99.61}, t0)
        self.assertEqual(held.get("coverage"), 99.61)
        self.assertIs(state.stage("closure"), held)

    def test_closure_stops_on_a_failed_coverage_step(self):
        state, paused = self.stage(pipeline.closure_stage, lambda: self.journal(
            cmd="coverage", rc=1, error="qrun said no"))
        self.assertIn("qrun said no", paused)
        self.assertEqual(state.stage("closure").get("iteration", 0), 0)     # the iteration is not used up


if __name__ == "__main__":
    unittest.main()
