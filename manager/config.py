"""Project configuration and the rule system.

A project is a directory with `vai.json`. Rules are named entries in its
`rules` section: some are text the agents read (shared/rules/<id>.md, or a
project override file), some are settings the manager itself enforces.
Every rule can be shown, changed, enabled or disabled; the manager refuses to
run until the current set has been confirmed by a human, and asks again
whenever it changes.
"""

import copy
import datetime
import glob
import hashlib
import json
import os

VAI_HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_NAME = "vai.json"

# Rules whose text goes into every agent's system prompt, in this order.
PROMPT_RULES = ["inputs", "ownership", "rtl_blind", "spec_questions", "eda", "traceability",
                "conventions", "answer"]

DEFAULT_RULES = {
    "inputs":         {"enabled": True, "kind": "prompt", "file": None,
                       "about": "The spec is the only source of truth; spec answers are binding."},
    "ownership":      {"enabled": True, "kind": "prompt+enforced", "file": None,
                       "about": "Only a file's owning role may change it; others send change requests. Enforced by snapshot/revert."},
    "rtl_blind":      {"enabled": True, "kind": "prompt+enforced", "file": None,
                       "about": "The RTL folder(s) are hidden from every agent (no read, search, list or "
                                "shell); tool logs are redacted of RTL source lines; the supervisor "
                                "flags read attempts and RTL lines copied into the environment.",
                       "paths": ["rtl"], "redact_logs": True, "copy_check_min_chars": 30},
    "spec_questions": {"enabled": True, "kind": "prompt", "file": None,
                       "about": "Never guess silently; raise questions, blocking ones pause the run."},
    "eda":            {"enabled": True, "kind": "prompt+enforced", "file": None,
                       "about": "How tools are launched. Agents may only use the vai_sim helper.",
                       "launcher": "qrun",
                       "qrun_path": "/tools/common/wrappers/qrun",
                       "custom_template": "",
                       "queue": "",
                       "cpus": 1,
                       "mem": "5G",
                       "max_parallel": 10,
                       "simulator": "xrun",
                       "sim_flags": "-uvm +define+UVM_PACKER_MAX_BYTES=10000",
                       "coverage_flags": "-coverage all -covoverwrite",
                       "pass_pattern": "S U C C E S S",
                       "job_timeout_s": 7200,
                       "imc": "imc",
                       "coverage_tcl": [
                           "merge {runs} -out {merged} -overwrite -metrics all",
                           "load -run {merged}",
                           "report -summary -metrics covergroup -out {report}",
                           "report -detail -metrics covergroup -out {detail}"
                       ],
                       "coverage_tcl_verified": False},
    "spec_analysis":  {"enabled": True, "kind": "enforced",
                       "about": "First stage: the spec_analyst finds the gaps in the source documents, "
                                "asks you guiding questions (options + a recommendation), and writes "
                                "our own verification spec, which every later agent builds from. "
                                "One full sweep finds every gap (up to max_gaps); you get them in "
                                "batches of max_questions_per_round; later rounds only ask what your "
                                "answers opened; after max_rounds question rounds it asks nothing more.",
                       "max_rounds": 4, "max_questions_per_round": 15, "max_gaps": 80,
                       "blocking_severities": ["critical", "major"],
                       "self_answer": True,
                       "self_answer_about": "self_answer on: the spec_analyst answers every question "
                                            "itself (its recommended option, with the reason), writes "
                                            "each question and answer in docs/spec_questions.md and "
                                            "docs/spec_answers.md, and nothing waits for you; you can "
                                            "still change any answer (vmanager.py answer Qn). The AL "
                                            "must cite every answered question (Qn), and the manager "
                                            "sends back the AL until it does."},
    "question_writer": {"enabled": True, "kind": "enforced",
                        "about": "Every question that reaches you is first rewritten by the question_writer "
                                 "for someone who knows the block but not every line of the spec: what this "
                                 "part does, the spec quote, a concrete example, each option with what it "
                                 "means for the design and for verification, and a recommendation with its "
                                 "reason. The technical original is kept under it. language: the language "
                                 "of the explanations (signal and register names stay as in the spec). "
                                 "include_self_answered: also explain the answers agents gave themselves.",
                        "language": "English", "include_self_answered": True, "batch_size": 12},
    "dut_bugs":       {"enabled": True, "kind": "enforced",
                       "about": "Failing tests: the failure_analyst finds whose bug it is (environment, "
                                "RTL, spec); every RTL-bug claim is challenged by the failure_reviewer; "
                                "upheld ones become bug reports (reports/bugs/) for you to confirm and "
                                "send to the designer. Tests failing on a known bug do not stop the run.",
                       "challenge": True, "pause_on_new": False, "max_disputes": 2},
    "run_limits":     {"enabled": True, "kind": "enforced",
                       "about": "What agents may run and how much: set once when the project starts, "
                                "enforced by vai_sim on every call (a refused call tells the agent why). "
                                "Where/how jobs launch (launcher, queue, cpus, mem) is the eda rule.",
                       "commands": ["compile", "run", "regress", "coverage"],
                       "tests": [],
                       "max_jobs_per_call": 20,
                       "max_seeds_per_test": 10,
                       "max_jobs_per_day": None,
                       "max_cpus": None,
                       "max_mem": None,
                       "coverage_runs": True,
                       "plusargs_allowed": True,
                       "hours": ""},
    "cleanup":        {"enabled": True, "kind": "enforced",
                       "about": "Run space cleaner (a program, not an agent): after every regression and on "
                                "`vmanager.py clean` it removes, inside runspace/ only, the simulator library "
                                "of every finished run, passing run logs beyond the newest keep_runs_per_test "
                                "per test, failing ones older than keep_failed_days (never those a bug or a "
                                "failure points at), reports beyond the newest keep_reports, waveforms older "
                                "than waves_keep_days and simulator scratch. Nothing younger than "
                                "min_age_minutes (a job may still use it). The coverage database stays unless "
                                "coverage_keep_days is set. auto: clean after every regression.",
                       "auto": True, "keep_runs_per_test": 2, "keep_failed_days": 7, "keep_reports": 10,
                       "waves_keep_days": 2, "min_age_minutes": 30, "coverage_keep_days": None},
    "traceability":   {"enabled": True, "kind": "prompt", "file": None,
                       "about": "Every artifact names the AL IDs it serves."},
    "conventions":    {"enabled": True, "kind": "prompt", "file": None,
                       "about": "Write like the reference environments.",
                       "conventions_file": None},
    "answer":         {"enabled": True, "kind": "prompt", "file": None,
                       "about": "Structured, honest answers; rule changes are proposed, never taken."},
    "review":         {"enabled": True, "kind": "enforced",
                       "about": "Review loops: max rounds before escalating to a human.",
                       "max_rounds": 3, "change_request_max_iterations": 10},
    "gates":          {"enabled": True, "kind": "enforced",
                       "about": "Stages that wait for human sign-off when done.",
                       "stages": ["spec", "al", "vp"]},
    "autonomy":       {"enabled": True, "kind": "enforced",
                       "about": "The team works on alone between sign-offs and asks you only at the gates "
                                "and when it truly cannot go on (infrastructure down, the supervisor, debug "
                                "iterations used up, a change no role may make). Questions from any agent: "
                                "the agent decides and writes it down. Rule change requests: kept for the "
                                "next sign-off, the team goes on with the current rules. A review that does "
                                "not converge: one last fix round, then the stage goes on with the open notes "
                                "recorded. Analyst/reviewer disputes on a failure: the reviewer's verdict "
                                "stands. A failed agent run is retried agent_retries times. Every such "
                                "decision is listed as 'decided without you' and shown at the next sign-off; "
                                "changing an answer reopens what depends on it. Off: every item stops the run.",
                       "agent_retries": 1},
    "continue":       {"enabled": True, "kind": "enforced",
                       "about": "Auto-continue: `run --wait` (and `submit --wait`) does not exit when the "
                                "run pauses; it sleeps, checks .vai/state.json every poll_seconds, and "
                                "goes on by itself as soon as you settle what it waits for (sign-off, "
                                "answer, decision). Gates still need you. It exits (code 4) after "
                                "max_wait_hours with no change; a usage limit is waited out and the "
                                "same step retried. submit_mem: mem_free of the grid job `submit` "
                                "queues. Off: --wait behaves like a plain run.",
                       "poll_seconds": 120, "max_wait_hours": 48, "submit_mem": "8G"},
    "loops":          {"enabled": True, "kind": "enforced",
                       "about": "Debug and coverage-closure iteration limits and goal.",
                       "max_debug_iterations": 5, "max_closure_iterations": 5,
                       "coverage_goal_percent": 100},
    "budget":         {"enabled": False, "kind": "enforced",
                       "about": "Stop when spend reaches a limit (USD).",
                       "usd_total": None, "usd_per_run": None},
    "dashboard":      {"enabled": True, "kind": "enforced",
                       "about": "Per-project progress web page (static file, rewritten on every change) "
                                "and the interactive dashboard's address. share: serve it on the "
                                "machine's network address for clients on the internal network (VPN) "
                                "only, behind the dashboard password (vmanager.py web-password).",
                       "static_file": "vai_dashboard.html", "refresh_s": 30,
                       "host": "127.0.0.1", "port": 8765, "serve_during_run": False,
                       "share": False, "share_host": "0.0.0.0",
                       "allowed_networks": ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12",
                                            "192.168.0.0/16", "::1/128", "fc00::/7"],
                       "session_hours": 12, "max_failed_logins": 5, "lockout_minutes": 10,
                       "tls_cert": "", "tls_key": ""},
    "site":           {"enabled": True, "kind": "enforced",
                       "about": "The project site (site/index.html) written by the site_author agent: "
                                "spec, AL, VP, coverage and status per AL ID. `after`: \"all\" or a "
                                "list of stage ids after which it is rebuilt.",
                       "after": "all", "max_fix_attempts": 1, "agents_refresh_s": 5},
    "supervisor":     {"enabled": True, "kind": "enforced",
                       "about": "After every agent run: check its claims against the sim journal and "
                                "its diff for ways to fake green (red_flags); the supervisor agent "
                                "confirms or dismisses (agent_review: flagged/always/never); confirmed "
                                "findings at escalate_severity or above stop the run.",
                       "agent_review": "flagged", "escalate_severity": "blocker",
                       "red_flags": None,
                       "allow": {"pass_banner": ["environment_author"],
                                 "severity_demotion": [], "ignore_bins": []}},
    "agents_runtime": {"enabled": True, "kind": "enforced",
                       "about": "How agent runs are launched.",
                       "claude": "claude", "model": "opus", "effort": "",
                       "models": {}, "run_timeout_s": 10800},
}

DEFAULT_CONFIG = {
    "block": "blk",
    "project_name": "blk_uvm_environment",
    "author": "",
    "company": "",
    "specs": ["specs/*"],
    "reference_envs": [],
    "ips": ["dv_agent"],
    "rtl_filelist": None,
    "smoke_test": None,
    "rules": DEFAULT_RULES,
}


class Project:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        path = os.path.join(self.root, CONFIG_NAME)
        if not os.path.exists(path):
            raise SystemExit(f"No {CONFIG_NAME} in {self.root}. Run: vmanager.py init {self.root}")
        with open(path) as f:
            raw = json.load(f)
        self.raw = raw
        self.cfg = merge_defaults(raw)
        with open(os.path.join(VAI_HOME, "manager", "roles.json")) as f:
            roles = json.load(f)
        roles.pop("_comment", None)
        self.roles = roles

    # ---- paths -------------------------------------------------------------
    @property
    def block(self):
        return self.cfg["block"]

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def vai_dir(self, *parts):
        p = self.path(".vai", *parts)
        os.makedirs(os.path.dirname(p) if parts else p, exist_ok=True)
        return p

    def rule(self, rule_id):
        return self.cfg["rules"][rule_id]

    def rule_on(self, rule_id):
        return self.cfg["rules"].get(rule_id, {}).get("enabled", False)

    def save(self):
        with open(self.path(CONFIG_NAME), "w") as f:
            json.dump(self.raw, f, indent=2)
            f.write("\n")

    # ---- inputs -------------------------------------------------------------
    def expand(self, patterns):
        out = []
        for p in patterns:
            full = p if os.path.isabs(p) else self.path(p)
            hits = sorted(glob.glob(full))
            out.extend(hits if hits else [])
        return out

    def specs(self):
        return self.expand(self.cfg["specs"])

    def hidden_dirs(self):
        """Absolute paths no agent may see (rule rtl_blind), plus the raw-log store."""
        if not self.rule_on("rtl_blind"):
            return []
        out = []
        for p in self.rule("rtl_blind").get("paths", []):
            full = p if os.path.isabs(p) else self.path(p)
            out.append(os.path.normpath(full))
        return out

    def raw_log_dir(self):
        return self.path(".vai", "hidden", "logs")

    def derived_spec_file(self):
        return self.path("docs", "spec", f"{self.block}_verification_spec.md")

    def derived_spec_ready(self, state=None):
        """The verification spec exists and its stage is done (and signed off when gated)."""
        if not os.path.exists(self.derived_spec_file()):
            return False
        if state is None:
            return True
        st = state.d["stages"].get("spec", {})
        gate = state.d["gates"].get("spec")
        return st.get("status") == "done" and not st.get("skipped") and gate in (None, "approved")

    def al_file(self):
        return self.path("docs", "al", f"{self.block}_attribute_list.md")

    def vp_file(self):
        return self.path("docs", "vp", f"{self.block}_verification_plan.md")

    def conventions_file(self):
        c = self.rule("conventions").get("conventions_file")
        if c:
            return c if os.path.isabs(c) else self.path(c)
        return os.path.join(VAI_HOME, "shared", "conventions.md")

    def ip_dirs(self):
        return self.expand(self.cfg.get("ips", []))

    def sim_helper(self):
        return f"python3 {os.path.join(VAI_HOME, 'manager', 'vai_sim.py')} --project {self.root}"

    # ---- rules ---------------------------------------------------------------
    def rule_text(self, rule_id):
        r = self.rule(rule_id)
        f = r.get("file")
        if f:
            path = f if os.path.isabs(f) else self.path(f)
        else:
            path = os.path.join(VAI_HOME, "shared", "rules", f"{rule_id}.md")
        with open(path) as fh:
            text = fh.read()
        # Plain replacement, so braces in a user's own rule text stay untouched.
        for key, value in self._rule_vars().items():
            text = text.replace("{" + key + "}", value)
        return text

    def _rule_vars(self):
        eda = self.rule("eda")
        launcher = eda.get("launcher", "qrun")
        if launcher == "qrun":
            note = (f"Jobs go to the compute grid through the lab wrapper `{eda['qrun_path']}` "
                    "(license and slot allocation policy); the helper submits, waits and "
                    "returns the log summary.")
        elif launcher == "direct":
            note = "Jobs run directly on this machine; the helper runs them and returns the log summary."
        else:
            note = (f"Jobs are launched with `{eda.get('custom_template', '')}`; the helper "
                    "runs them and returns the log summary.")
        return {
            "sim_helper": self.sim_helper(),
            "launcher_note": note,
            "conventions_file": self.conventions_file(),
            "reference_envs": ", ".join(self.cfg.get("reference_envs", [])) or "none listed",
            "rtl_paths": ", ".join(f"`{p}`" for p in self.hidden_dirs()) or "none",
        }

    def prompt_rules(self):
        parts = []
        for rid in PROMPT_RULES:
            if self.rule_on(rid):
                parts.append(f"<!-- rule:{rid} -->\n" + self.rule_text(rid).strip())
        return "\n\n".join(parts)

    def rules_fingerprint(self):
        h = hashlib.sha256()
        h.update(json.dumps(self.cfg["rules"], sort_keys=True).encode())
        h.update(self.prompt_rules().encode())
        conv = self.conventions_file()
        if os.path.exists(conv):
            with open(conv, "rb") as f:
                h.update(f.read())
        return h.hexdigest()

    def rules_summary(self):
        lines = []
        for rid, r in self.cfg["rules"].items():
            state = "ON " if r.get("enabled") else "off"
            settings = {k: v for k, v in r.items()
                        if k not in ("enabled", "kind", "about", "file")}
            src = r.get("file") or ("shared/rules/%s.md" % rid if "prompt" in r.get("kind", "") else "-")
            lines.append(f"[{state}] {rid:15s} {r.get('about', '')}")
            lines.append(f"       kind={r.get('kind')}  text={src}")
            if settings:
                lines.append(f"       settings={json.dumps(settings)}")
        return "\n".join(lines)


def merge_defaults(raw):
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    for k, v in raw.items():
        if k != "rules":
            cfg[k] = v
    for rid, r in raw.get("rules", {}).items():
        base = cfg["rules"].get(rid, {"enabled": True, "kind": "prompt", "file": None})
        base = copy.deepcopy(base)
        base.update(r)
        cfg["rules"][rid] = base
    return cfg


def today_mm_yyyy():
    return datetime.date.today().strftime("%m/%Y")
