#!/usr/bin/env python3
"""vmanager — the manager agent of the verification team.

    vmanager.py init <project_dir> --block ctrl --specs "specs/*" ...
    vmanager.py clean [--dry-run]          # clean the run space (cleanup rule)
    vmanager.py rules [list|show ID|set ID key=value|enable ID|disable ID|edit ID|confirm]
    vmanager.py run [--stage ID] [--until ID]
    vmanager.py status
    vmanager.py approve GATE | reject GATE "comments"
    vmanager.py answer Qn "answer"
    vmanager.py resolve En "decision"
    vmanager.py rule-change RCn applied|rejected "note"
    vmanager.py web [--host 127.0.0.1] [--port 8765]     # review dashboard
    vmanager.py site [--facts-only]                      # rebuild the project site now
    vmanager.py supervision                              # what the supervisor found
    vmanager.py limits [--ask]                           # run conditions (asked at init)

All commands take --project DIR (default: current directory).
"""

import argparse
import copy
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import autocontinue                               # noqa: E402
import pipeline                                   # noqa: E402
import runlock                                    # noqa: E402
from config import (CONFIG_NAME, DEFAULT_CONFIG, PROMPT_RULES, VAI_HOME,  # noqa: E402
                    Project)
from state import State                           # noqa: E402


# ---------------------------------------------------------------------------
# Rules: checked, asked, changeable
# ---------------------------------------------------------------------------
def rules_snapshot(project):
    """Per rule: its settings and the hash of its text, to show only what changed."""
    import hashlib
    snap = {}
    for rid, r in project.cfg["rules"].items():
        text = project.rule_text(rid) if rid in PROMPT_RULES else ""
        if rid == "conventions" and os.path.exists(project.conventions_file()):
            with open(project.conventions_file()) as f:
                text += f.read()
        snap[rid] = {"settings": json.loads(json.dumps(r)),
                     "text_sha": hashlib.sha256(text.encode()).hexdigest()}
    return snap


def rules_changes(old, new):
    out = []
    for rid in sorted(set(old) | set(new)):
        a, b = old.get(rid), new.get(rid)
        if a == b:
            continue
        if a is None:
            out.append(f"  {rid}: new rule {json.dumps(b['settings'])}")
            continue
        if b is None:
            out.append(f"  {rid}: removed")
            continue
        for k in sorted(set(a["settings"]) | set(b["settings"])):
            if k == "about":
                continue
            va, vb = a["settings"].get(k), b["settings"].get(k)
            if va != vb:
                out.append(f"  {rid}.{k}: {json.dumps(va)} -> {json.dumps(vb)}")
        if a["text_sha"] != b["text_sha"]:
            out.append(f"  {rid}: its text changed (vmanager.py rules show {rid})")
    return out


def confirm_rules(project, state):
    state.d["rules_confirmed"] = project.rules_fingerprint()
    state.d["rules_confirmed_snapshot"] = rules_snapshot(project)
    state.save()


def ensure_rules_confirmed(project, state, interactive):
    fp = project.rules_fingerprint()
    if state.d.get("rules_confirmed") == fp:
        return True
    old = state.d.get("rules_confirmed_snapshot")
    changes = rules_changes(old, rules_snapshot(project)) if old else []
    if old and changes:
        print("These rules changed since you confirmed them:\n")
        print("\n".join(changes))
    else:
        print("The rules have not been confirmed yet:\n")
        print(project.rules_summary())
        print("\nRun conditions (what agents may run, and how):")
        print(run_conditions_text(project))
    print("\nShow a rule's full text with `vmanager.py rules show ID`; change it with "
          "`rules set`, `rules edit`, `rules enable/disable`.")
    if interactive and sys.stdin.isatty():
        reply = input("\nConfirm these rules and continue? [y/N] ").strip().lower()
        if reply == "y":
            confirm_rules(project, state)
            return True
    print("\nNot confirmed. Run `vmanager.py rules confirm` when they are right.")
    return False


def _parse_value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def cmd_rules(project, state, args):
    action = args.action or "list"
    rules = project.raw.setdefault("rules", {})
    if action == "list":
        print(project.rules_summary())
        ok = state.d.get("rules_confirmed") == project.rules_fingerprint()
        print("\nConfirmed: " + ("yes" if ok else "NO — run `vmanager.py rules confirm`"))
    elif action == "show":
        rid = args.args[0]
        print(json.dumps(project.rule(rid), indent=2))
        if rid in PROMPT_RULES:
            print("\n--- text the agents get ---\n" + project.rule_text(rid))
    elif action == "set":
        rid, assignments = args.args[0], args.args[1:]
        if rid not in project.cfg["rules"]:
            raise SystemExit(f"unknown rule {rid}")
        for a in assignments:
            key, _, value = a.partition("=")
            rules.setdefault(rid, {})[key] = _parse_value(value)
        project.save()
        print(f"rule {rid} updated; confirm again with `vmanager.py rules confirm`")
    elif action in ("enable", "disable"):
        rid = args.args[0]
        rules.setdefault(rid, {})["enabled"] = action == "enable"
        project.save()
        print(f"rule {rid} {action}d; confirm again with `vmanager.py rules confirm`")
    elif action == "edit":
        rid = args.args[0]
        if rid not in PROMPT_RULES:
            raise SystemExit(f"{rid} has no text; change its settings with `rules set`")
        dest = project.path("rules", f"{rid}.md")
        if not os.path.exists(dest):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy(os.path.join(VAI_HOME, "shared", "rules", f"{rid}.md"), dest)
        rules.setdefault(rid, {})["file"] = os.path.relpath(dest, project.root)
        project.save()
        print(f"Edit {dest}; the project now uses it for rule {rid}. Then `rules confirm`.")
    elif action == "confirm":
        confirm_rules(project, state)
        print("rules confirmed")
    else:
        raise SystemExit(f"unknown rules action {action}")


# ---------------------------------------------------------------------------
# Run conditions: asked once at init, enforced by vai_sim, re-confirmed on change
# ---------------------------------------------------------------------------
CONDITIONS = [  # (rule, key, question, kind)
    ("eda", "launcher", "How are jobs launched: qrun / direct / custom", "str"),
    ("eda", "qrun_path", "Path of the qrun wrapper", "str"),
    ("eda", "imc", "The imc program (full path if it is not in PATH)", "str"),
    ("eda", "queue", "Grid queue (empty = default)", "str"),
    ("eda", "cpus", "CPUs per job", "int"),
    ("eda", "mem", "Memory per job (e.g. 5G)", "str"),
    ("eda", "max_parallel", "Jobs at the same time", "int"),
    ("run_limits", "commands", "Allowed commands (comma list of compile,run,regress,coverage)", "list"),
    ("run_limits", "tests", "Allowed tests (comma list of patterns, empty = any)", "list"),
    ("run_limits", "max_jobs_per_call", "Most jobs in one regression call", "int"),
    ("run_limits", "max_seeds_per_test", "Most seeds per test in one call", "int"),
    ("run_limits", "max_jobs_per_day", "Most jobs per day (empty = no limit)", "int?"),
    ("run_limits", "coverage_runs", "Allow runs with coverage (y/n)", "bool"),
    ("run_limits", "hours", "Allowed hours, e.g. 20:00-07:00 (empty = any time)", "str"),
]


def run_conditions_text(project):
    lines = []
    for rid, key, question, _kind in CONDITIONS:
        if rid == "eda" and key == "qrun_path" and project.rule("eda").get("launcher") != "qrun":
            continue
        lines.append(f"  {question:62s} {json.dumps(project.rule(rid).get(key))}")
    if not project.rule_on("run_limits"):
        lines.append("  (rule run_limits is disabled: vai_sim does not enforce the limits)")
    return "\n".join(lines)


def _convert(kind, text):
    text = text.strip()
    if kind == "int":
        return int(text)
    if kind == "int?":
        return int(text) if text else None
    if kind == "list":
        return [x.strip() for x in text.split(",") if x.strip()]
    if kind == "bool":
        return text.lower() in ("y", "yes", "true", "1")
    return text


def ask_run_conditions(project):
    """Ask each condition with the current value as default; save to vai.json."""
    print("\nRun conditions — what the agents may run and how. Enter keeps the value shown.\n")
    rules = project.raw.setdefault("rules", {})
    for rid, key, question, kind in CONDITIONS:
        if rid == "eda" and key == "qrun_path" and project.rule("eda").get("launcher") != "qrun":
            continue
        cur = project.rule(rid).get(key)
        shown = ",".join(cur) if isinstance(cur, list) else ("" if cur is None else
                                                              ("y" if cur is True else
                                                               "n" if cur is False else cur))
        while True:
            reply = input(f"{question} [{shown}]: ")
            if not reply.strip():
                break
            try:
                value = _convert(kind, reply)
            except ValueError:
                print("  not a number, try again")
                continue
            rules.setdefault(rid, {})[key] = value
            project.cfg["rules"][rid][key] = value
            break
    project.save()


def cmd_limits(project, state, args):
    if args.ask:
        if not sys.stdin.isatty():
            raise SystemExit("limits --ask needs a terminal; or use `rules set run_limits key=value`")
        ask_run_conditions(project)
        project = Project(project.root)
    print("Run conditions:\n" + run_conditions_text(project))
    ok = state.d.get("rules_confirmed") == project.rules_fingerprint()
    print("\nConfirmed: " + ("yes" if ok else "NO — `vmanager.py rules confirm` (or the next `run` asks)"))


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def cmd_init(args):
    root = os.path.abspath(args.project_dir)
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, CONFIG_NAME)
    if os.path.exists(path):
        raise SystemExit(f"{path} exists")
    cfg = {k: copy.deepcopy(v) for k, v in DEFAULT_CONFIG.items() if k != "rules"}
    cfg["block"] = args.block
    cfg["project_name"] = args.project_name or f"{args.block}_uvm_environment"
    cfg["author"] = args.author or ""
    cfg["company"] = args.company or ""
    if args.specs:
        cfg["specs"] = args.specs
    if args.reference_envs:
        cfg["reference_envs"] = args.reference_envs
    if args.ips:
        cfg["ips"] = args.ips
    cfg["rules"] = {}
    with open(path, "w") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    for d in ("docs", "sv", "runspace", "reports", ".vai", "rtl"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    print(f"created {path}")
    project = Project(root)
    if not project.specs():
        print(f"warning: no spec file matches {project.cfg['specs']}")
    if sys.stdin.isatty():
        ask_run_conditions(project)
        project = Project(root)
    else:
        print("Set the run conditions with `vmanager.py limits --ask` (or `rules set`).")
    ensure_rules_confirmed(project, State(project), interactive=True)


def _continue_rule(project):
    return project.cfg["rules"].get("continue", {})


def _log_runner(project, text):
    """What the runner did and why it exited: stdout (the grid job's log) and .vai/runner.log."""
    line = f"{runlock.now()} {text}"
    print(line, flush=True)
    with open(project.vai_dir("runner.log"), "a") as f:
        f.write(line + "\n")


def _refresh_pages(project):
    """Show the runner's new state on the progress page without touching state.json."""
    try:
        State(project).write_pages()
    except Exception as e:
        print(f"     (dashboard not updated: {e})")


def cmd_run(project, state, args):
    wait = getattr(args, "wait", False)
    if wait and not _continue_rule(project).get("enabled", True):
        print("rule `continue` is off: --wait runs like a plain run (exits when it pauses)")
        wait = False
    try:
        runlock.acquire(project, mode="wait" if wait else "run")
    except SystemExit as e:
        print(str(e))
        return runlock.REFUSED
    import signal   # qdel / a node shutdown: leave through `finally`, so the lock is released
    for sig in (signal.SIGTERM, signal.SIGUSR1, signal.SIGUSR2):
        signal.signal(sig, lambda signum, _frame: sys.exit(128 + signum))
    _refresh_pages(project)
    try:
        if not wait:
            if not ensure_rules_confirmed(project, state, interactive=True):
                return 2
            try:
                pipeline.run(project, state, only=args.stage, until=args.until)
            except pipeline.Paused as p:
                print("\nPAUSED — waiting for you:\n")
                print(str(p))
                return 3
            return 0
        return _run_waiting(project, args)
    finally:
        runlock.release()
        pipeline.USAGE_RETRY["on"] = False
        _refresh_pages(project)


def _run_waiting(project, args):
    """`run --wait`: run; on a pause, wait for the engineer, then run again (same process)."""
    root = project.root
    rule = _continue_rule(project)
    poll = float(rule.get("poll_seconds", 120))
    max_h = float(rule.get("max_wait_hours", 48))
    pipeline.USAGE_RETRY.update(on=True, max_s=max_h * 3600)
    _log_runner(project, f"[continue] runner started (job {os.environ.get('JOB_ID') or '-'}, "
                         f"pid {os.getpid()}); poll every {poll:g} s, give up after {max_h:g} h without change")
    while True:
        project = Project(root)       # rules and answers may have changed while waiting
        state = State(project)
        try:
            if not ensure_rules_confirmed(project, state, interactive=sys.stdin.isatty()):
                keys = ["rules:confirm"]
            else:
                pipeline.run(project, state, only=args.stage, until=args.until)
                _log_runner(project, "[continue] exit 0: " + (f"stopped after stage {args.until} as asked"
                                                             if args.until else "every stage is done"))
                return 0
        except pipeline.Paused as p:
            print("\nPAUSED — waiting for you:\n")
            print(str(p))
            keys = autocontinue.blocking_items(state.d)
            if not keys:
                _log_runner(project, "[continue] exit 3: paused, but nothing to wait for was found")
                return 3
        except pipeline.UsageGaveUp as e:
            _log_runner(project, f"[continue] exit 4: {e}")
            return autocontinue.TIMED_OUT
        except BaseException as e:
            _log_runner(project, f"[continue] exit: {type(e).__name__}: {e}")
            raise
        labels = [autocontinue.label(k) for k in keys]

        def announce():
            runlock.update(state="waiting", since=runlock.now(), agent=None, waiting_for=labels)
            _refresh_pages(project)
            _log_runner(project, f"[continue] waiting for: {', '.join(labels)} "
                                 "(no agent runs while waiting)")
        outcome, detail = autocontinue.wait_for(
            state.path, keys, poll, max_h * 3600,
            fingerprint=lambda: Project(root).rules_fingerprint(),
            heartbeat=lambda: runlock.update(checked=runlock.now()),
            log=lambda t: _log_runner(project, t), on_start=announce)
        if outcome == "timed_out":
            _log_runner(project, f"[continue] exit 4: waited {max_h:g} h with no change; still waiting "
                                 f"for: {detail}. Settle it, then `vmanager.py submit --wait`.")
            return autocontinue.TIMED_OUT
        _log_runner(project, f"[continue] resuming: {detail}")
        runlock.update(state="running", since=runlock.now(), waiting_for=[])


QSUB_JOB = "runspace/vai_run_job.sh"
QSUB_LOG = "runspace/vai_run_job.out"


def submit(project, wait=True, mem=None, qsub="qsub"):
    """Queue `run [--wait]` as a grid job. Returns (exit code, message)."""
    import re
    import shlex
    import subprocess
    mem = mem or _continue_rule(project).get("submit_mem", "8G")
    if not re.match(r"^\d+(\.\d+)?[KMGTkmgt]?$", str(mem)):
        return 2, f"bad memory size {mem!r} (e.g. 8G)"
    lock, live, why = runlock.status(project, max_age_s=0)
    if live:
        return runlock.REFUSED, f"not submitted: a runner is alive: {runlock.describe(lock)} ({why})"
    os.makedirs(project.path("runspace"), exist_ok=True)
    script = project.path(QSUB_JOB)
    with open(script, "w") as f:
        f.write("#!/bin/bash\n# Written by `vmanager.py submit`: one pipeline run as a grid job.\n"
                f"cd {shlex.quote(project.root)} || exit 1\n"
                f"exec {shlex.quote(sys.executable)} {shlex.quote(os.path.abspath(__file__))} "
                f"--project {shlex.quote(project.root)} run{' --wait' if wait else ''}\n")
    os.chmod(script, 0o755)
    cmd = [qsub, "-cwd", "-V", "-N", "vai-run", "-l", f"mem_free={mem}", "-o", QSUB_LOG, "-j", "y", QSUB_JOB]
    try:
        r = subprocess.run(cmd, cwd=project.root, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, f"qsub failed: {e}"
    m = re.search(r"\bjob\s+(\d+)", r.stdout) or re.search(r"^\s*(\d+)", r.stdout)
    if r.returncode != 0 or not m:
        return 1, f"qsub failed (rc {r.returncode}): {(r.stderr or r.stdout).strip()[:500]}"
    runlock.write_queued(project, m.group(1), "wait" if wait else "run")
    State(project).write_pages()      # the AL and Coverage pages start the run up to date
    _log_runner(project, f"[continue] submitted job {m.group(1)}: {' '.join(cmd)} (in {project.root})")
    return 0, m.group(1)


def cmd_submit(project, state, args):
    rc, msg = submit(project, wait=args.wait, mem=args.mem)
    print(f"submitted job {msg} (log: {project.path(QSUB_LOG)})" if rc == 0 else msg)
    return rc


def cmd_status(project, state, _args):
    print(f"Project {project.root}  block={project.block}")
    print(f"Agent runs: {state.d['runs']}   spend: ${state.d['cost_usd']:.2f}")
    lock, live, why = runlock.status(project, max_age_s=0)
    print("Runner: " + (runlock.describe(lock) + (f" — waiting for: {', '.join(lock.get('waiting_for') or [])}"
                                                   if lock.get("state") == "waiting" else "")
                        if live else "none" + (f" (stale lock: {why})" if lock else "")
                        + " — start one with `vmanager.py submit --wait`"))
    print("\nStages:")
    for sid in pipeline.STAGE_IDS:
        st = state.d["stages"].get(sid, {"status": "pending"})
        extra = ""
        if "round" in st:
            extra = f" round {st['round']}"
        if "iteration" in st:
            extra = f" iteration {st['iteration']}"
        gate = state.d["gates"].get(sid)
        print(f"  {sid:14s} {st['status']}{extra}" + (f"  [gate: {gate}]" if gate else ""))
    import covview
    bad = covview.problem(project, state)
    if bad:
        print(f"\nCOVERAGE: the last coverage step gave no report ({bad[0]}):\n  "
              + bad[1].replace("\n", "\n  "))
    new_ad = [d for d in state.d.get("auto_decisions", []) if not d.get("seen")]
    if new_ad:
        print(f"\nDecided without you since the last sign-off: {len(new_ad)}  "
              f"(listed on the next sign-off; dashboard: Progress)")
        for d in new_ad[-15:]:
            print(f"  {d['id']} [{d['stage']}] {d['what']}")
    kept = [r for r in state.d["rule_changes"] if r["status"] == "pending" and r.get("deferred")]
    if kept:
        print("\nRule changes kept for you (nothing waits on them; decide any time):")
        for r in kept:
            print("  " + (state.rule_change_text(r) if r.get("clear") else
                          f"{r['id']} ({r['from_role']}, rule {r['rule_id']}): {r['proposed_change']}"
                          f"\n      vmanager.py rule-change {r['id']} applied|rejected \"note\""))
    open_q = [q for q in state.d["questions"] if q["answer"] is None]
    open_cr = [c for c in state.d["change_requests"] if c["status"] in ("open", "escalated")]
    print(f"\nOpen spec questions: {len(open_q)}  (docs/spec_questions.md)")
    for q in open_q:
        c = q.get("clear") or {}
        print(f"  {q['id']} [{q.get('severity') or ('blocking' if q['blocking'] else 'open')}] "
              + (f"{c.get('title')}: {c['plain_question']}" if c else q["question"]))
        if c.get("example"):
            print(f"       example: {c['example']}")
        for i, o in enumerate(q.get("options") or [], 1):
            e = (c.get("options") or [])[i - 1] if i - 1 < len(c.get("options") or []) else None
            print(f"       {i}. {e['text'] + ' — ' + e['meaning'] if e else o}"
                  + ("   <- recommended" if c.get("recommended_option") == i else ""))
        if q.get("recommended"):
            print(f"       recommended: {q['recommended']}   (vmanager.py answer {q['id']} ok)")
    print(f"Open change requests: {len(open_cr)}")
    blockers = state.blockers()
    print("\nWaiting for you:" if blockers else "\nNothing waits for you.")
    for b in blockers:
        print("  - " + b)
    if state.d.get("rules_confirmed") != project.rules_fingerprint():
        print("  - rules not confirmed (vmanager.py rules list / rules confirm)")


def _stage_author(stage_id):
    for sid, author, *_rest in pipeline.STAGES:
        if sid == stage_id:
            return author or ("debug_runner" if sid in ("debug", "closure") else None)
    return None


def _decision_log(project, text):
    pipeline._append(project.path("docs", "decisions.md"), text)


def cmd_approve(project, state, args):
    state.d["gates"][args.gate] = "approved"
    for d in state.d.get("auto_decisions", []):   # shown on the sign-off card: now seen
        d["seen"] = True
    state.add_event("human", _stage_author(args.gate), "approve", f"{args.gate} signed off",
                    stage=args.gate)
    state.save()
    _decision_log(project, f"- Gate `{args.gate}` approved.")
    print(f"gate {args.gate} approved")


def cmd_reject(project, state, args):
    if not str(getattr(args, "comments", "") or "").strip():
        raise SystemExit("write what to change: reject GATE \"comments\"")
    st = state.stage(args.gate)
    st["status"] = "in_progress"
    st["human_notes"] = [{"id": f"{args.gate}-human-{len(st.get('history', [])) + 1}",
                          "severity": "blocker", "location": "whole artifact",
                          "issue": args.comments, "spec_ref": "human review",
                          "suggestion": ""}]
    state.d["gates"][args.gate] = None
    state.add_event("human", _stage_author(args.gate), "notes", f"{args.gate} rejected: {args.comments}",
                    stage=args.gate)
    state.save()
    _decision_log(project, f"- Gate `{args.gate}` rejected: {args.comments}")
    print(f"gate {args.gate} rejected; the author gets your comments on the next `run`")


def resolve_answer(q, text, choice=None):
    """`2` -> option 2; `ok` / `accept` -> the recommendation; anything else is the answer.
    With a choice and a text, the text is added as detail."""
    options = q.get("options") or []
    text = (text or "").strip()
    picked = None
    if choice not in (None, ""):
        picked = options[int(choice) - 1] if str(choice).isdigit() and 0 < int(choice) <= len(options) \
            else (q.get("recommended") if choice == "recommended" else None)
    elif text.isdigit() and 0 < int(text) <= len(options):
        picked, text = options[int(text) - 1], ""
    elif text.lower() in ("ok", "accept", "yes", "recommended") and q.get("recommended"):
        picked, text = q["recommended"], ""
    if picked and text:
        return f"{picked} — {text}"
    return picked or text


def _reopen_for_answer(state, q, old):
    """The engineer changed an answer an agent gave itself: the spec and the AL take the new one."""
    note = {"id": f"{q['id']}-changed", "severity": "blocker", "location": q["id"],
            "issue": f"The engineer changed the answer to {q['id']} ({q['question']}). New answer: "
                     f"{q['answer']}. Old answer, no longer valid: {old}.",
            "spec_ref": q["id"], "suggestion": f"Apply the new answer everywhere it matters and cite {q['id']}."}
    spec = state.d["stages"].get("spec", {})
    if spec and not spec.get("analysis_done"):
        spec["converged"] = False            # one more follow-up round applies the new answer
        spec["answered_at_last_call"] = -1
    reopened = []
    for sid in ("spec", "al", "vp", "refmodel"):
        st = state.d["stages"].get(sid)
        if not st or not st.get("authored") or st.get("skipped"):
            continue
        st.setdefault("human_notes", []).append(dict(note))
        st["round"] = 0
        if st.get("status") == "done":
            st["status"] = "in_progress"
            state.d["gates"].pop(sid, None)
        reopened.append(sid)
    later = [s[0] for s in pipeline.STAGES
             if s[0] not in ("spec", "al", "vp", "refmodel") and state.d["stages"].get(s[0], {}).get("status") == "done"]
    if reopened:
        print(f"reopened {', '.join(reopened)} to apply the new answer")
    if later:
        print(f"note: {', '.join(later)} were built on the old answer; reject their gates or send "
              f"notes if they must change")


def cmd_answer(project, state, args):
    q = state.find("questions", args.id)
    args.text = resolve_answer(q, getattr(args, "text", ""), getattr(args, "choice", None))
    if not args.text:
        raise SystemExit("empty answer")
    old = q["answer"]
    q["answer"] = args.text
    state.add_event("human", q["from_role"], "answer", f"{q['id']}: {args.text}", ref=q["id"])
    if q.get("self_answered"):
        q["self_answered"] = False
        q["answered_by"] = "engineer"
        if args.text.strip() == str(old or "").strip():
            q["confirmed"] = True             # the engineer kept the team's answer: nothing to redo
        else:
            q["changed_from"] = old
            _reopen_for_answer(state, q, old)
    state.save()
    pipeline.write_questions_doc(project, state)
    pipeline._append(project.path("docs", "spec_answers.md"),
                     f"## {q['id']}\n\n- Question: {q['question']}\n- Spec ref: {q.get('spec_ref') or q.get('where', '')}\n"
                     f"- **Answer:** {args.text}\n")
    print(f"{q['id']} answered")


def cmd_clean(project, state, args):
    """Clean the run space (see manager/cleanup.py and the cleanup rule)."""
    import cleanup
    cleanup.clean(project, state, dry_run=bool(getattr(args, "dry_run", False)))
    return 0


def cmd_resolve(project, state, args):
    e = state.find("escalations", args.id)
    choice = getattr(args, "choice", None)
    opts = (e.get("clear") or {}).get("options") or []
    if not choice and str(getattr(args, "text", "")).strip().isdigit() and opts:
        choice, args.text = args.text.strip(), ""      # `resolve E2 1`: option 1
    if choice and str(choice).isdigit() and 1 <= int(choice) <= len(opts):
        picked = opts[int(choice) - 1]["text"]
        args.text = picked + (f" — {args.text}" if getattr(args, "text", "") else "")
    if not getattr(args, "text", ""):
        raise SystemExit("empty decision")
    e["status"], e["decision"] = "resolved", args.text
    state.add_event("human", _stage_author(e["stage"].split(":")[0]) or "manager", "decision",
                    f"{e['id']}: {args.text}", stage=e["stage"].split(":")[0], ref=e["id"])
    stage_id = e["stage"].split(":")[0]
    st = state.d["stages"].get(stage_id)
    authored = {s[0] for s in pipeline.STAGES if s[1]}
    if st is not None:
        if "round" in st or stage_id in authored:
            st["round"] = 0
            st["human_notes"] = [{"id": f"{e['id']}-decision", "severity": "blocker",
                                  "location": e["what"], "issue": args.text,
                                  "spec_ref": "human decision", "suggestion": ""}]
        if "iteration" in st:
            st["iteration"] = 0
        st["status"] = "in_progress"
    state.save()
    _decision_log(project, f"- {e['id']} ({e['what']}): {args.text}")
    print(f"{e['id']} resolved")


def cmd_bug(project, state, args):
    """Suspected RTL bugs: list, confirm (send to the designer), reject (not a bug), fixed (retest)."""
    bugs = state.d["bugs"]
    if not args.id:
        if not bugs:
            print("no RTL bugs found")
        for b in bugs:
            print(f"{b['id']:4s} {b['status']:10s} {b['title']}\n     runs: {', '.join(b['runs'][:4])}"
                  f"{' …' if len(b['runs']) > 4 else ''}   report: {b.get('report', '')}")
        return 0
    b = state.find("bugs", args.id)
    action, note = (args.action or "").lower(), args.note or ""
    when = time.strftime("%Y-%m-%d %H:%M")
    if action == "confirm":
        b["status"] = "confirmed"
        b["history"].append(f"{when}: confirmed by the engineer{': ' + note if note else ''}")
    elif action == "reject":
        if not note:
            raise SystemExit('say why: vmanager.py bug B1 reject "the spec allows ..."')
        b["status"], b["human_reason"] = "rejected", note
        b["history"].append(f"{when}: rejected by the engineer: {note}")
    elif action == "fixed":
        b["status"] = "retest"
        b["history"].append(f"{when}: the designer says fixed{': ' + note if note else ''}; retest")
    else:
        raise SystemExit("use: vmanager.py bug [B1 confirm|reject \"why\"|fixed]")
    if action in ("reject", "fixed"):
        # back to debugging: a rejected claim goes back to the analyst, a fix gets a retest
        st = state.d["stages"].get(b["stage"]) or state.d["stages"].get("debug")
        if st is not None:
            st["status"], st["iteration"] = "in_progress", 0
    pipeline.write_bug_report(project, b)
    state.add_event("human", "failure_analyst" if action == "reject" else "debug_runner", "decision",
                    f"{b['id']} {action}{': ' + note if note else ''}", stage=b["stage"].split("_")[0],
                    ref=b["id"])
    state.save()
    _decision_log(project, f"- Bug {b['id']} ({b['title']}) {action}{': ' + note if note else ''}")
    print(f"{b['id']} {b['status']}")


def apply_rule_setting(project, state, rc):
    """`rule-change RCn apply`: set the one setting the question_writer found, then mark it applied.
    The rules stay confirmed if they were: this change is the one the engineer just accepted."""
    st = (rc.get("clear") or {}).get("setting")
    if not st:
        raise SystemExit(f"{rc['id']} is not a single rule setting: make the change, then "
                         f"`rule-change {rc['id']} applied`")
    if st["rule_id"] not in project.cfg["rules"]:
        raise SystemExit(f"unknown rule {st['rule_id']}")
    was_confirmed = state.d.get("rules_confirmed") == project.rules_fingerprint()
    old = project.cfg["rules"][st["rule_id"]].get(st["key"])
    project.raw.setdefault("rules", {}).setdefault(st["rule_id"], {})[st["key"]] = _parse_value(st["value"])
    project.save()
    project = Project(project.root)
    if was_confirmed:
        confirm_rules(project, state)
    print(f"rule {st['rule_id']}: {st['key']} = {st['value']} (was {old!r})")
    return f"set {st['rule_id']}.{st['key']} = {st['value']} (was {old!r})"


def explain_now(project, state):
    """Explain the waiting items now (question_writer), without a run. Returns (rc, message)."""
    lock, live, _why = runlock.status(project, max_age_s=0)
    if live and lock.get("state") == "running":
        return runlock.REFUSED, ("a runner is running agents now; it explains new items itself. "
                                 "Try again when it waits.")
    waiting = ([q for q in state.d["questions"] if q["answer"] is None]
               + [r for r in state.d["rule_changes"] if r["status"] == "pending"]
               + [e for e in state.d["escalations"] if e["status"] == "open"])
    for it in waiting:                   # a second try for items whose explanation failed before
        it.pop("clear_failed", None)
    rule = project.cfg["rules"].get("question_writer", {})
    todo = pipeline._to_explain(project, state, rule)
    if not todo:
        return 0, "nothing to explain"
    pipeline.clarify_questions(project, state)
    failed = [it["id"] for it in todo if it.get("clear_failed")]
    return (1 if failed else 0), (f"explained {len(todo) - len(failed)} item(s)"
                                  + (f"; failed: {', '.join(failed)}" if failed else ""))


def cmd_explain(project, state, args):
    rc, msg = explain_now(project, state)
    print(msg)
    return rc


def cmd_rule_change(project, state, args):
    rc = state.find("rule_changes", args.id)
    if args.verdict == "apply":
        done = apply_rule_setting(project, state, rc)
        args.verdict, args.note = "applied", ((args.note or "") + f" [{done}]").strip()
    if args.verdict not in ("applied", "rejected"):
        raise SystemExit("verdict must be apply, applied or rejected")
    if args.verdict == "rejected" and not str(getattr(args, "note", "") or "").strip():
        raise SystemExit("write why not: it is sent to the agent")
    rc["status"], rc["decision"] = args.verdict, args.note or ""
    state.add_event("human", rc["from_role"], "rule_change", f"{rc['id']} {args.verdict}: {args.note or ''}",
                    ref=rc["id"])
    state.save()
    _decision_log(project, f"- Rule change {rc['id']} on `{rc['rule_id']}` {args.verdict}: "
                           f"{rc['proposed_change']} {args.note or ''}")
    print(f"{rc['id']} {args.verdict}")


def cmd_site(project, state, args):
    import sitefacts
    if args.facts_only:
        facts = sitefacts.prepare(project, state)
        sitefacts.write_facts_js(project, facts)
        print(f"facts: {project.path('.vai', 'site', 'facts.json')}")
        print(f"       {project.path('site', 'data', 'facts.js')}")
        return 0
    pipeline.publish_site(project, state, "manual", force=True)
    site = state.d.get("site", {})
    print(site.get("summary", ""))
    for p in site.get("problems", []):
        print("  problem: " + p)
    print(f"site: {project.path('site', 'index.html')}")
    return 1 if site.get("problems") else 0


def cmd_supervision(project, state, _args):
    recs = state.d.get("supervision", [])
    if not recs:
        print("The supervisor has found nothing.")
    for r in recs:
        print(f"{r['id']} {r['time']} {r['role']} [{r['step']}]"
              + ("  STOPPED THE RUN" if r["stopped"] else ""))
        for f in r["findings"]:
            tag = f"dismissed: {f['dismissed']}" if "dismissed" in f else f["severity"]
            print(f"   - {f['what']}  ({tag})")
        if r.get("review"):
            print(f"   supervisor: {r['review']}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default=".")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init")
    p.add_argument("project_dir")
    p.add_argument("--block", required=True)
    p.add_argument("--project-name")
    p.add_argument("--author")
    p.add_argument("--company")
    p.add_argument("--specs", nargs="+")
    p.add_argument("--reference-envs", nargs="+")
    p.add_argument("--ips", nargs="+")

    p = sub.add_parser("rules")
    p.add_argument("action", nargs="?")
    p.add_argument("args", nargs="*")

    p = sub.add_parser("run")
    p.add_argument("--stage", choices=pipeline.STAGE_IDS)
    p.add_argument("--until", choices=pipeline.STAGE_IDS)
    p.add_argument("--web", action="store_true", help="serve the interactive dashboard while running")
    p.add_argument("--wait", action="store_true",
                   help="on a pause, wait for your sign-off/answer and go on by itself (rule continue)")
    p = sub.add_parser("submit", help="queue `run` as a grid job (qsub); refused while a runner is alive")
    p.add_argument("--wait", action="store_true", help="the job runs `run --wait`")
    p.add_argument("--mem", default=None, help="mem_free of the job (default: rule continue.submit_mem)")

    sub.add_parser("status")
    p = sub.add_parser("approve")
    p.add_argument("gate")
    p = sub.add_parser("reject")
    p.add_argument("gate")
    p.add_argument("comments")
    p = sub.add_parser("answer", help='answer Qn "text" | answer Qn 2 (option 2) | answer Qn ok (recommended)')
    p.add_argument("id")
    p.add_argument("text")
    p = sub.add_parser("resolve", help='resolve En "decision" | resolve En 2 (option 2 of the explanation)')
    p.add_argument("id")
    p.add_argument("text")
    p = sub.add_parser("web", help="serve the dashboard; --share: on the internal network (VPN), password required")
    p.add_argument("--host", default=None, help="address to bind (default: the dashboard rule)")
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--share", action="store_true",
                   help="serve on this machine's network address: internal network clients only, with a password")
    sub.add_parser("web-password", help="set the shared dashboard's password (stored as a hash in ~/.vai_web_password)")
    p = sub.add_parser("site")
    p.add_argument("--facts-only", action="store_true",
                   help="only refresh the status data, no agent run")
    sub.add_parser("supervision")
    p = sub.add_parser("limits", help="show the run conditions; --ask to change them")
    p.add_argument("--ask", action="store_true")
    p = sub.add_parser("bug", help='RTL bugs: bug (list) | bug B1 confirm | bug B1 reject "why" | bug B1 fixed')
    p.add_argument("id", nargs="?")
    p.add_argument("action", nargs="?")
    p.add_argument("note", nargs="?")
    sub.add_parser("explain", help="explain the waiting questions, rule changes and escalations now (question_writer)")
    p = sub.add_parser("clean", help="clean the run space: old run libraries, logs, reports, waveforms (cleanup rule)")
    p.add_argument("--dry-run", action="store_true", help="only list what would be removed")
    p = sub.add_parser("rule-change", help='rule-change RCn apply (one-click setting) | applied | rejected "why"')
    p.add_argument("id")
    p.add_argument("verdict")
    p.add_argument("note", nargs="?")

    args = ap.parse_args(argv)
    if args.cmd == "init":
        return cmd_init(args)
    if args.cmd == "web-password":
        import webauth
        return 0 if webauth.ask_password() else 1
    project = Project(args.project)
    state = State(project)
    commands = {"rules": cmd_rules, "approve": cmd_approve, "reject": cmd_reject,
                "answer": cmd_answer, "resolve": cmd_resolve, "rule-change": cmd_rule_change,
                "bug": cmd_bug, "submit": cmd_submit, "clean": cmd_clean}
    if args.cmd == "web":
        import web
        web.serve(project.root, commands, host=args.host, port=args.port, share=args.share or None)
        return 0
    if args.cmd == "run":
        dash = project.rule("dashboard")
        if args.web or dash.get("serve_during_run"):
            import web
            web.serve(project.root, commands, background=True)
        print(f"progress page: {project.path(dash.get('static_file', 'vai_dashboard.html'))}")
    handler = {"rules": cmd_rules, "run": cmd_run, "status": cmd_status,
               "approve": cmd_approve, "reject": cmd_reject, "answer": cmd_answer,
               "resolve": cmd_resolve, "rule-change": cmd_rule_change,
               "site": cmd_site, "supervision": cmd_supervision, "bug": cmd_bug,
               "limits": cmd_limits, "submit": cmd_submit, "explain": cmd_explain,
               "clean": cmd_clean}[args.cmd]
    return handler(project, state, args) or 0


if __name__ == "__main__":
    sys.exit(main())
