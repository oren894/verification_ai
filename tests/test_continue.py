"""Tests for auto-continue: `run --wait`, the runner lock and `submit`.

Run: python3 -m unittest discover -s tests -v   (Python 3.9, stdlib only)

The agents are a fake `claude` (tests/fake_claude.py); `qsub` and `qstat` are fake
scripts put first on PATH. No grid and no Claude account are needed.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MANAGER = os.path.join(ROOT, "manager")
VMANAGER = os.path.join(MANAGER, "vmanager.py")
FAKE_CLAUDE = os.path.join(HERE, "fake_claude.py")
sys.path.insert(0, MANAGER)

import autocontinue  # noqa: E402
import pipeline      # noqa: E402
import runner        # noqa: E402


def make_project(root, **cont):
    os.makedirs(os.path.join(root, "specs"))
    with open(os.path.join(root, "specs", "ctr.md"), "w") as f:
        f.write("# CTR\n\n## 2.1 Counting\nThe counter counts when en=1.\n")
    rules = {"agents_runtime": {"claude": FAKE_CLAUDE},
             "spec_analysis": {"enabled": False},
             "site": {"enabled": False},
             "supervisor": {"enabled": False},
             "continue": dict({"poll_seconds": 0.2, "max_wait_hours": 1}, **cont)}
    with open(os.path.join(root, "vai.json"), "w") as f:
        json.dump({"block": "ctr", "project_name": "ctr_env", "specs": ["specs/*.md"],
                   "reference_envs": [], "ips": [], "rtl_filelist": None, "smoke_test": None,
                   "rules": rules}, f)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vai_cont_")
        self.proj = os.path.join(self.tmp, "proj")
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        self.env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ.get("PATH", ""),
                        FAKE_LOG=os.path.join(self.tmp, "calls.log"), PYTHONDONTWRITEBYTECODE="1")
        self.env.pop("JOB_ID", None)
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
                p.wait()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def vm(self, *args, env=None, check=False):
        r = subprocess.run([sys.executable, VMANAGER, "--project", self.proj] + list(args),
                           env=env or self.env, capture_output=True, text=True, timeout=120)
        if check:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def start(self, *args):
        log = open(os.path.join(self.tmp, "runner.out"), "w")
        self.addCleanup(log.close)
        p = subprocess.Popen([sys.executable, VMANAGER, "--project", self.proj] + list(args),
                             env=self.env, stdout=log, stderr=subprocess.STDOUT, text=True)
        self.procs.append(p)
        return p

    def output(self):
        with open(os.path.join(self.tmp, "runner.out")) as f:
            return f.read()

    def wait_until(self, cond, timeout=60, what="condition"):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if cond():
                return
            time.sleep(0.1)
        self.fail(f"timed out waiting for {what}\n--- runner output:\n{self.output()}")

    def lock(self):
        try:
            with open(os.path.join(self.proj, ".vai", "runner.lock")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def calls(self):
        try:
            with open(self.env["FAKE_LOG"]) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def fake_tool(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write("#!/bin/bash\n" + textwrap.dedent(body))
        os.chmod(path, 0o755)

    def waiting(self):
        lk = self.lock()
        return bool(lk and lk.get("state") == "waiting")


class WaitTests(Base):
    def test_pause_then_approve_resumes(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        p = self.start("run", "--wait", "--until", "al")
        self.wait_until(self.waiting, what="the runner to wait at the al gate")
        lk = self.lock()
        self.assertEqual(lk["waiting_for"], ["sign-off of al"])
        self.assertEqual(lk["pid"], p.pid)
        n_calls = len(self.calls())
        time.sleep(1.0)                      # several polls: no agent runs while waiting
        self.assertEqual(len(self.calls()), n_calls)
        self.assertIsNone(p.poll())
        self.vm("approve", "al", check=True)
        self.assertEqual(p.wait(timeout=60), 0, self.output())
        out = self.output()
        self.assertIn("resuming: sign-off of al", out)
        self.assertIn("exit 0: stopped after stage al as asked", out)
        self.assertIsNone(self.lock(), "the lock is released on exit")

    def test_unrelated_change_does_not_resume(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        p = self.start("run", "--wait", "--until", "al")
        self.wait_until(self.waiting, what="waiting")
        n_calls = len(self.calls())
        path = os.path.join(self.proj, ".vai", "state.json")
        with open(path) as f:
            d = json.load(f)
        d["questions"].append({"id": "Q9", "question": "unrelated", "blocking": False, "answer": None,
                               "from_role": "vp_author", "spec_ref": "x"})
        d["gates"]["vp"] = "approved"        # another gate: not the one it waits for
        with open(path, "w") as f:
            json.dump(d, f)
        self.wait_until(lambda: "still waiting for: sign-off of al" in self.output(), what="the change seen")
        time.sleep(0.8)
        self.assertIsNone(p.poll(), "an unrelated change must not resume or end the run")
        self.assertTrue(self.waiting())
        self.assertEqual(len(self.calls()), n_calls)
        self.vm("approve", "al", check=True)
        self.assertEqual(p.wait(timeout=60), 0, self.output())

    def test_reject_settles_the_gate_too(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        p = self.start("run", "--wait", "--until", "al")
        self.wait_until(self.waiting, what="waiting")
        self.vm("reject", "al", "add more", check=True)
        # it resumes, the author applies the notes, and it waits for the gate again
        self.wait_until(lambda: self.output().count("waiting for: sign-off of al") >= 2, what="second wait")
        self.assertIn("resuming: sign-off of al", self.output())
        self.vm("approve", "al", check=True)
        self.assertEqual(p.wait(timeout=60), 0, self.output())

    def test_max_wait_exit(self):
        make_project(self.proj, max_wait_hours=1.0 / 3600)   # one second
        self.vm("rules", "confirm", check=True)
        p = self.start("run", "--wait", "--until", "al")
        self.assertEqual(p.wait(timeout=60), autocontinue.TIMED_OUT, self.output())
        out = self.output()
        self.assertIn("exit 4: waited", out)
        self.assertIn("sign-off of al", out)
        with open(os.path.join(self.proj, ".vai", "runner.log")) as f:
            self.assertIn("exit 4", f.read())
        self.assertIsNone(self.lock())

    def test_waits_for_rules_confirmation(self):
        make_project(self.proj)
        p = self.start("run", "--wait", "--until", "al")
        self.wait_until(self.waiting, what="waiting for rules")
        self.assertEqual(self.lock()["waiting_for"], ["rules confirmation (vmanager.py rules confirm)"])
        self.vm("rules", "confirm", check=True)
        self.wait_until(lambda: (self.lock() or {}).get("waiting_for") == ["sign-off of al"], what="al gate")
        self.vm("approve", "al", check=True)
        self.assertEqual(p.wait(timeout=60), 0, self.output())

    def test_plain_run_still_exits_3(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        r = self.vm("run", "--until", "al")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIsNone(self.lock())


class WaitForUnitTests(unittest.TestCase):
    """autocontinue.wait_for with a fake clock: no real sleeping."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vai_wf_")
        self.path = os.path.join(self.dir, "state.json")
        self.write({"gates": {"al": "pending"}, "questions": []})

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, d):
        with open(self.path, "w") as f:
            json.dump(d, f)
        st = os.stat(self.path)                       # make every write visible to the mtime check
        self.n = getattr(self, "n", 0) + 1
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns + self.n * 1000))

    def test_settled_before_the_wait_starts(self):
        self.write({"gates": {"al": "approved"}, "questions": []})
        started = []
        out = autocontinue.wait_for(self.path, ["gate:al"], 1, 100, sleep=lambda s: None,
                                    on_start=lambda: started.append(1))
        self.assertEqual(out[0], "resumed")
        self.assertEqual(started, [], "no wait is announced when nothing is left to wait for")

    def test_resumes_only_when_every_item_is_settled(self):
        t = [0.0]
        steps = [{"gates": {"al": "pending"}, "questions": [{"id": "Q1", "blocking": True, "answer": "x"}]},
                 {"gates": {"al": "approved"}, "questions": [{"id": "Q1", "blocking": True, "answer": "x"}]}]
        self.write({"gates": {"al": "pending"}, "questions": [{"id": "Q1", "blocking": True, "answer": None}]})

        def sleep(s):
            t[0] += s
            if steps:
                self.write(steps.pop(0))
        out = autocontinue.wait_for(self.path, ["gate:al", "question:Q1"], 120, 3600, sleep=sleep,
                                    clock=lambda: t[0], log=lambda m: None)
        self.assertEqual(out[0], "resumed")
        self.assertEqual(t[0], 240)

    def test_no_state_file_yet(self):
        os.remove(self.path)
        t = [0.0]

        def sleep(s):
            t[0] += s
            if t[0] >= 240:
                self.write({"rules_confirmed": "fp"})
        out = autocontinue.wait_for(self.path, ["rules:confirm"], 120, 3600, sleep=sleep,
                                    clock=lambda: t[0], fingerprint=lambda: "fp", log=lambda m: None)
        self.assertEqual(out, ("resumed", "rules confirmation (vmanager.py rules confirm)"))

    def test_times_out_without_change(self):
        t = [0.0]

        def sleep(s):
            t[0] += s
        out = autocontinue.wait_for(self.path, ["gate:al"], 120, 3600, sleep=sleep, clock=lambda: t[0])
        self.assertEqual(out[0], "timed_out")
        self.assertEqual(t[0], 3600)


class UsageLimitTests(unittest.TestCase):
    def test_parse_reset(self):
        now = 1_800_000_000.0
        self.assertEqual(autocontinue.parse_reset("Claude AI usage limit reached|1800003600", now), 1800003600)
        t = autocontinue.parse_reset("usage limit reached, resets at 2027-01-15T10:00:00+00:00", now)
        self.assertEqual(t, now + 7200)           # now is 2027-01-15 08:00 UTC
        self.assertGreater(autocontinue.parse_reset("You've hit your limit · resets 3pm (UTC)", now), now)
        self.assertLessEqual(autocontinue.parse_reset("You've hit your limit · resets 3pm (UTC)", now) - now,
                             86400)
        self.assertIsNone(autocontinue.parse_reset("usage limit reached", now))
        self.assertTrue(autocontinue.is_usage_limit("Claude AI usage limit reached|1800003600"))
        self.assertFalse(autocontinue.is_usage_limit("review limit reached after 3 rounds"))

    def test_wait_time(self):
        now = 1_800_000_000.0
        self.assertAlmostEqual(autocontinue.usage_wait_s("usage limit reached|1800000600", 1, now), 660)
        self.assertEqual(autocontinue.usage_wait_s("usage limit reached", 1, now), 300)
        self.assertEqual(autocontinue.usage_wait_s("usage limit reached", 3, now), 1200)
        self.assertEqual(autocontinue.usage_wait_s("usage limit reached", 9, now), 3600)   # backs off up to 1 h

    def _fake(self, failures):
        calls = []

        def fake_run_agent(project, state, role, task, kind, payload, label):
            calls.append(role)
            if len(calls) <= failures:
                raise runner.UsageLimit("al_author failed: usage", "usage limit reached|%d" % (time.time() + 30))
            return {"summary": "ok"}
        return calls, fake_run_agent

    def _state(self):
        class S:
            d = {"events": []}

            def add_event(self, *a, **k):
                self.d["events"].append(a)

            def save(self):
                pass
        return S()

    def test_retry_same_step(self):
        calls, fake = self._fake(failures=2)
        slept = []
        old_run, old_retry = pipeline.run_agent, dict(pipeline.USAGE_RETRY)
        pipeline.run_agent = fake
        pipeline.USAGE_RETRY.update(on=True, max_s=3600, sleep=slept.append)
        try:
            answer = pipeline._run_with_usage_retry(None, self._state(), "al_author", "t", "author", None, "al")
        finally:
            pipeline.run_agent = old_run
            pipeline.USAGE_RETRY.clear()
            pipeline.USAGE_RETRY.update(old_retry)
        self.assertEqual(answer, {"summary": "ok"})
        self.assertEqual(calls, ["al_author"] * 3, "the same step is retried")
        self.assertEqual(len(slept), 2)
        self.assertTrue(all(80 <= s <= 95 for s in slept), slept)   # until the reset (+60 s margin)

    def test_gives_up_after_max_wait(self):
        calls, fake = self._fake(failures=99)
        old_run, old_retry = pipeline.run_agent, dict(pipeline.USAGE_RETRY)
        pipeline.run_agent = fake
        pipeline.USAGE_RETRY.update(on=True, max_s=200, sleep=lambda s: None)
        try:
            with self.assertRaises(pipeline.UsageGaveUp):
                pipeline._run_with_usage_retry(None, self._state(), "al_author", "t", "author", None, "al")
        finally:
            pipeline.run_agent = old_run
            pipeline.USAGE_RETRY.clear()
            pipeline.USAGE_RETRY.update(old_retry)
        self.assertEqual(len(calls), 3, "90 s + 90 s fit in 200 s; the third wait would not")

    def test_no_retry_without_wait(self):
        calls, fake = self._fake(failures=1)
        old_run = pipeline.run_agent
        pipeline.run_agent = fake
        try:
            self.assertFalse(pipeline.USAGE_RETRY["on"])
            with self.assertRaises(runner.UsageLimit):
                pipeline._run_with_usage_retry(None, self._state(), "al_author", "t", "author", None, "al")
        finally:
            pipeline.run_agent = old_run


class UsageLimitEndToEnd(Base):
    def test_usage_limit_with_the_fake_claude(self):
        """The first agent call hits the usage limit; --wait waits for the reset and retries."""
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.env["FAKE_USAGE_ONCE"] = os.path.join(self.tmp, "usage_once")
        # Margin and back-off are shortened for the test through a site hook.
        hook = os.path.join(self.tmp, "hook")
        os.makedirs(hook)
        with open(os.path.join(hook, "sitecustomize.py"), "w") as f:
            f.write("import sys; sys.path.insert(0, %r)\n"
                    "import autocontinue, pipeline\n"
                    "pipeline.USAGE_RETRY['wait_s'] = lambda text, attempt: 0.5\n" % MANAGER)
        self.env["PYTHONPATH"] = hook
        p = self.start("run", "--wait", "--until", "al")
        self.wait_until(lambda: (self.lock() or {}).get("waiting_for") == ["sign-off of al"],
                        what="the al gate after the retry")
        out = self.output()
        self.assertIn("usage limit reached in al_author", out)
        self.assertEqual(self.calls()[0].split()[0], "al_author")
        self.assertEqual(self.calls()[1].split()[0], "al_author", "the same step is retried")
        self.vm("approve", "al", check=True)
        self.assertEqual(p.wait(timeout=60), 0, self.output())


class LockTests(Base):
    def write_lock(self, **lk):
        os.makedirs(os.path.join(self.proj, ".vai"), exist_ok=True)
        with open(os.path.join(self.proj, ".vai", "runner.lock"), "w") as f:
            json.dump(dict({"start": "2026-12-22 10:00:00", "state": "running", "token": "t"}, **lk), f)

    def test_refused_while_holder_alive(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.procs.append(holder)
        self.write_lock(host=socket.gethostname(), pid=holder.pid, job_id=None)
        for args in (["run", "--until", "al"], ["run", "--wait", "--until", "al"]):
            r = self.vm(*args)
            self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
            self.assertIn("Another runner holds", r.stdout)
        self.assertEqual(self.lock()["pid"], holder.pid, "the live holder's lock is left alone")
        self.assertEqual(self.calls(), [])

    def test_dead_pid_taken_over(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        self.write_lock(host=socket.gethostname(), pid=dead.pid, job_id=None)
        r = self.vm("run", "--until", "al")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("WARNING: taking over a dead runner lock", r.stdout)
        self.assertIsNone(self.lock())

    def test_other_host_checked_with_qstat(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.write_lock(host="node-17", pid=4321, job_id="777")
        self.fake_tool("qstat", 'echo "$@" >> "%s/qstat.args"; exit 0\n' % self.tmp)   # job alive
        r = self.vm("run", "--until", "al")
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertIn("job 777 is in the grid", r.stdout)
        with open(os.path.join(self.tmp, "qstat.args")) as f:
            self.assertEqual(f.read().split(), ["-j", "777"])
        self.fake_tool("qstat", "echo 'Following jobs do not exist: 777' >&2; exit 1\n")  # job gone
        r = self.vm("run", "--until", "al")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("WARNING: taking over", r.stdout)


class SubmitTests(Base):
    def test_submit_builds_the_qsub_line(self):
        make_project(self.proj, submit_mem="12G")
        self.fake_tool("qsub", '''\
            printf '%%s\\n' "$@" > "%s/qsub.args"
            pwd > "%s/qsub.cwd"
            echo 'Your job 4242 ("vai-run") has been submitted'
            ''' % (self.tmp, self.tmp))
        self.fake_tool("qstat", "exit 0\n")   # the queued job exists
        r = self.vm("submit", "--wait")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("submitted job 4242", r.stdout)
        with open(os.path.join(self.tmp, "qsub.args")) as f:
            argv = f.read().split("\n")[:-1]
        self.assertEqual(argv, ["-cwd", "-V", "-N", "vai-run", "-l", "mem_free=12G",
                                "-o", "runspace/vai_run_job.out", "-j", "y", "runspace/vai_run_job.sh"])
        with open(os.path.join(self.tmp, "qsub.cwd")) as f:
            self.assertEqual(os.path.realpath(f.read().strip()), os.path.realpath(self.proj))
        with open(os.path.join(self.proj, "runspace", "vai_run_job.sh")) as f:
            script = f.read()
        self.assertIn(f"--project {self.proj} run --wait", script)
        self.assertIn(f"cd {self.proj}", script)
        self.assertTrue(os.access(os.path.join(self.proj, "runspace", "vai_run_job.sh"), os.X_OK))
        lk = self.lock()
        self.assertEqual((lk["job_id"], lk["state"]), ("4242", "queued"))

        # a second submit is refused while the queued job lives
        r = self.vm("submit", "--wait", "--mem", "4G")
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertIn("not submitted", r.stdout)

        # the job itself, once started, takes its own queued lock without a warning
        self.vm("rules", "confirm", check=True)
        env = dict(self.env, JOB_ID="4242")
        r = self.vm("run", "--until", "al", env=env)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertNotIn("WARNING", r.stdout)

    def test_submit_mem_option_and_plain(self):
        make_project(self.proj)
        self.fake_tool("qsub", 'printf "%%s\\n" "$@" > "%s/qsub.args"; echo "Your job 9 (x) has been submitted"\n'
                       % self.tmp)
        r = self.vm("submit", "--mem", "16G")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.tmp, "qsub.args")) as f:
            self.assertIn("mem_free=16G", f.read().split())
        with open(os.path.join(self.proj, "runspace", "vai_run_job.sh")) as f:
            self.assertTrue(f.read().rstrip().endswith(" run"))

    def test_submit_refuses_live_runner(self):
        make_project(self.proj)
        holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.procs.append(holder)
        os.makedirs(os.path.join(self.proj, ".vai"))
        with open(os.path.join(self.proj, ".vai", "runner.lock"), "w") as f:
            json.dump({"host": socket.gethostname(), "pid": holder.pid, "state": "waiting", "token": "t"}, f)
        self.fake_tool("qsub", 'touch "%s/qsub.called"; echo "Your job 1 (x) has been submitted"\n' % self.tmp)
        r = self.vm("submit", "--wait")
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "qsub.called")))


class DashboardTests(Base):
    def test_pages_render(self):
        """Page errors are swallowed during a run, so render every page here."""
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        self.vm("run", "--until", "al")
        import agents_view
        import config
        import state as state_mod
        import web
        proj = config.Project(self.proj)
        st = state_mod.State(proj)
        self.assertIn("Runner", agents_view.body(proj, st))
        self.assertIn("Runner", web.progress_page(proj, st))
        self.assertIn("Start run", web.progress_page(proj, st, acted=True))
        web.write_static(proj, st)
        with open(os.path.join(self.proj, "vai_dashboard.html")) as f:
            self.assertIn("Runner", f.read())

    def test_sigterm_releases_the_lock(self):
        make_project(self.proj)
        self.vm("rules", "confirm", check=True)
        p = self.start("run", "--wait", "--until", "al")
        self.wait_until(self.waiting, what="waiting")
        p.terminate()
        p.wait(timeout=30)
        self.assertIsNone(self.lock())

    def test_runner_card_states(self):
        make_project(self.proj)
        import config
        import web
        proj = config.Project(self.proj)
        self.assertIn("No runner", web.runner_card(proj))
        self.assertIn("Start run", web.runner_card(proj))
        self.assertNotIn("Start run", web.runner_card(proj, static=True))
        self.assertIn("no runner is waiting", web.runner_card(proj, acted=True))
        os.makedirs(os.path.join(self.proj, ".vai"), exist_ok=True)
        with open(os.path.join(self.proj, ".vai", "runner.lock"), "w") as f:
            json.dump({"host": socket.gethostname(), "pid": os.getpid(), "job_id": "55", "state": "waiting",
                       "since": "2026-12-22 10:00:00", "waiting_for": ["sign-off of al"], "token": "x"}, f)
        import runlock
        runlock._CACHE.clear()
        card = web.runner_card(proj)
        self.assertIn("Waiting", card)
        self.assertIn("sign-off of al", card)
        self.assertIn("job 55", card)
        self.assertIn(socket.gethostname(), card)
        self.assertNotIn("Start run", card)


if __name__ == "__main__":
    unittest.main()
