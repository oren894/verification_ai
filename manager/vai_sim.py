#!/usr/bin/env python3
"""vai_sim — the only way agents compile and simulate.

    vai_sim.py --project DIR compile
    vai_sim.py --project DIR run --test NAME [--seed N] [--coverage] [--plusargs "+A=1 +B"]
    vai_sim.py --project DIR regress --tests T1,T2 [--seeds 5] [--coverage] [--plusargs "+define+X +A=1"]
    vai_sim.py --project DIR coverage

How jobs are launched comes from the project's `eda` rule (`vmanager.py rules
show eda`): `qrun` (batch through the lab wrapper, then wait for the job),
`direct` (run here), or `custom` (a command template with {cmd}).
Logs go to runspace/logs/ and are summarised on stdout; exit 0 = pass.
"""

import argparse
import datetime
import fnmatch
import glob
import json
import os
import random
import re
import shlex
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import Project  # noqa: E402

ERROR_PATTERNS = [re.compile(p) for p in (r"\*E,", r"\*F,", r"^Error", r"UVM_FATAL @", r"UVM_ERROR @")]
UVM_COUNT = re.compile(r"^(UVM_ERROR|UVM_FATAL)\s*:\s*(\d+)", re.M)


# ---------------------------------------------------------------------------
# File list: list_full.f with missing role sub-lists skipped
# ---------------------------------------------------------------------------
def resolved_filelist(project, runspace):
    src = project.path("list_full.f")
    if not os.path.exists(src):
        raise SystemExit("list_full.f does not exist yet (environment author's file)")
    out, skipped = [], []
    with open(src) as f:
        for line in f:
            m = re.match(r"\s*-f\s+(\S+)", line)
            if m and not os.path.exists(os.path.normpath(os.path.join(runspace, m.group(1)))):
                skipped.append(m.group(1))
                out.append("# (vai_sim: missing, skipped) " + line)
                continue
            out.append(line)
    rtl = project.cfg.get("rtl_filelist")
    if rtl:
        out.insert(0, f"-f {rtl if os.path.isabs(rtl) else project.path(rtl)}\n")
    dest = os.path.join(runspace, "logs", "vai_list.f")
    with open(dest, "w") as f:
        f.writelines(out)
    return dest, skipped


# ---------------------------------------------------------------------------
# Launching
# ---------------------------------------------------------------------------
class Job:
    def __init__(self, name, args, log, tool=None):
        self.name, self.args, self.log = name, args, log
        self.tool = tool            # None = the eda rule's simulator
        self.launch_error = ""      # why the job never started
        self.job_id, self.proc, self.done, self.launch_out = None, None, False, ""


def tool_command(project, program):
    """(program name, environment). A tool given with its path runs by its bare name with its
    directory first in PATH: qrun names the grid job after the program and refuses a "/"."""
    program = os.path.expanduser(program)
    if "/" not in program:
        return program, None
    full = program if os.path.isabs(program) else project.path(program)
    folder, name = os.path.split(os.path.normpath(full))
    return name, dict(os.environ, PATH=folder + os.pathsep + os.environ.get("PATH", os.defpath))


def launch(project, runspace, job):
    """Start the job. One that does not start is done, with the reason in job.launch_error."""
    try:
        _launch(project, runspace, job)
    except OSError as e:
        job.launch_out = str(e)
        _not_started(project, job)


def _not_started(project, job):
    job.done = True
    said, _n = redact_text(job.launch_out.strip()[-1500:], project.hidden_dirs(), project.root)
    job.launch_error = f"job `{job.name}` did not start. The launcher said: {said or 'nothing'}"
    JOBS["error"] = job.launch_error


def _launch(project, runspace, job):
    eda = project.rule("eda")
    name, env = tool_command(project, job.tool or eda.get("simulator", "xrun"))
    tool = [name] + job.args
    launcher = eda.get("launcher", "qrun")
    if launcher == "qrun":
        cmd = [eda["qrun_path"], "-m", str(eda.get("mem", "5G")), "-n", str(eda.get("cpus", 1))]
        if eda.get("queue"):
            cmd += ["-q", eda["queue"]]
        cmd += tool
        p = subprocess.run(cmd, cwd=runspace, capture_output=True, text=True, env=env)
        job.launch_out = p.stdout + p.stderr
        m = re.search(r"Your job (\d+)", job.launch_out)
        if not m:
            _not_started(project, job)
            return
        job.job_id = m.group(1)
    elif launcher == "direct":
        job.proc = subprocess.Popen(tool, cwd=runspace, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        line = eda["custom_template"].replace("{cmd}", shlex.join(tool))
        job.proc = subprocess.Popen(line, shell=True, cwd=runspace, env=env,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def finished(job):
    if job.done:
        return True
    if job.proc is not None:
        job.done = job.proc.poll() is not None
    elif job.job_id is not None:
        p = subprocess.run(["qstat", "-j", job.job_id], capture_output=True, text=True)
        job.done = p.returncode != 0 or "do not exist" in (p.stdout + p.stderr)
    return job.done


def wait_all(project, jobs, timeout):
    start = time.time()
    while not all(finished(j) for j in jobs):
        if time.time() - start > timeout:
            for j in jobs:
                if not j.done and j.job_id:
                    subprocess.run(["qdel", j.job_id], capture_output=True)
            break
        time.sleep(10)
    # The grid writes logs over NFS; give them time to appear.
    for j in jobs:
        for _ in range(0 if j.launch_error else 30):   # one that never started writes no log
            if os.path.exists(j.log) and os.path.getsize(j.log) > 0:
                break
            time.sleep(2)


def run_jobs(project, runspace, jobs):
    eda = project.rule("eda")
    max_par = int(eda.get("max_parallel", 10))
    pending, running = list(jobs), []
    while pending or running:
        while pending and len(running) < max_par:
            j = pending.pop(0)
            launch(project, runspace, j)
            running.append(j)
        wait_all(project, running[:1], eda.get("job_timeout_s", 7200))
        running = [j for j in running if not finished(j)]
    wait_all(project, jobs, 60)


# ---------------------------------------------------------------------------
# Log summary
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Hidden RTL: tool logs must not show RTL source lines to the agents
# ---------------------------------------------------------------------------
TOOL_LINE = re.compile(r"^\s*(xrun|xmvlog|xmelab|xmsim|xmvhdl|ncvlog|ncelab|ncsim|imc|irun)\b|\*[EWFN],|^\s*\|")
DIAG = re.compile(r"\*[EWFN],")


def redact_text(text, hidden, root):
    """Keep messages, file names and line numbers; drop RTL source lines the tools echo."""
    if not hidden:
        return text, 0
    names = sorted(set(hidden + [os.path.relpath(h, root) for h in hidden]), key=len, reverse=True)
    lines = text.splitlines()
    drop = set()
    for i, line in enumerate(lines):
        if not any(n in line for n in names):
            continue
        if DIAG.search(line):
            # The tool echoes the offending source line (and a caret line) just before.
            for j in (i - 1, i - 2):
                if j >= 0 and not DIAG.search(lines[j]) and not TOOL_LINE.match(lines[j]) \
                        and lines[j].strip():
                    drop.add(j)
    out, n = [], 0
    for i, line in enumerate(lines):
        if i in drop:
            out.append("    [RTL source line hidden]")
            n += 1
            continue
        for name in names:
            line = line.replace(name, "<hidden RTL>")
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else ""), n


def redact_log(project, path):
    """Keep the raw log where only the human can read it; leave a redacted copy in place."""
    rule = project.rule("rtl_blind")
    hidden = project.hidden_dirs()
    if not hidden or not rule.get("redact_logs", True) or not os.path.exists(path):
        return
    with open(path, errors="replace") as f:
        text = f.read()
    red, _n = redact_text(text, hidden, project.root)
    if red == text:
        return
    raw_dir = project.raw_log_dir()
    os.makedirs(raw_dir, exist_ok=True)
    with open(os.path.join(raw_dir, os.path.basename(path)), "w") as f:
        f.write(text)
    with open(path, "w") as f:
        f.write(red)


def summarise(project, job, need_pass_pattern):
    eda = project.rule("eda")
    res = {"name": job.name, "log": job.log, "result": "fail", "errors": [], "tail": ""}
    if not os.path.exists(job.log):
        res["errors"] = [f"no log produced. launcher said: {job.launch_out.strip()[-500:]}"]
        return res
    redact_log(project, job.log)
    with open(job.log, errors="replace") as f:
        text = f.read()
    lines = text.splitlines()
    res["errors"] = [l for l in lines if any(p.search(l) for p in ERROR_PATTERNS)][:30]
    counts = {k: int(v) for k, v in UVM_COUNT.findall(text)}
    res["uvm_counts"] = counts
    ok = not res["errors"] and not any(counts.values())
    if need_pass_pattern:
        ok = ok and eda.get("pass_pattern", "S U C C E S S") in text
    res["result"] = "pass" if ok else "fail"
    res["tail"] = "\n".join(lines[-40:])
    return res


def report(results):
    for r in results:
        print(f"=== {r['name']}: {r['result'].upper()}   log: {r['log']}")
        if r.get("uvm_counts"):
            print(f"    UVM counts: {r['uvm_counts']}")
        for e in r["errors"]:
            print(f"    {e}")
        if r["result"] != "pass":
            print("    --- log tail ---\n" + "\n".join("    " + l for l in r["tail"].splitlines()))
    passed = sum(r["result"] == "pass" for r in results)
    print(f"\n{passed}/{len(results)} passed")
    return 0 if passed == len(results) else 1


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def sim_args(project, listf, extra):
    eda = project.rule("eda")
    return shlex.split(eda.get("sim_flags", "")) + ["-f", listf] + extra


# ---------------------------------------------------------------------------
# Run limits: what the human allowed when the project started (rule run_limits)
# ---------------------------------------------------------------------------
REFUSED = 2
JOBS = {"count": 0, "refused": "", "error": "", "runs": []}


def _mem_gb(text):
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([kKmMgGtT]?)[bB]?\s*", str(text))
    if not m:
        return None
    scale = {"": 1, "k": 1 / 1024 ** 2, "m": 1 / 1024, "g": 1, "t": 1024}[m.group(2).lower()]
    return float(m.group(1)) * scale


def _in_hours(window, now=None):
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", window or "")
    if not m:
        return True
    now = now or datetime.datetime.now()
    t = now.hour * 60 + now.minute
    a = int(m.group(1)) * 60 + int(m.group(2))
    b = int(m.group(3)) * 60 + int(m.group(4))
    return a <= t < b if a <= b else (t >= a or t < b)


def _jobs_today(project):
    path = project.path(".vai", "sim_calls.jsonl")
    if not os.path.exists(path):
        return 0
    start = datetime.datetime.combine(datetime.date.today(), datetime.time()).timestamp()
    n = 0
    with open(path) as f:
        for line in f:
            try:
                c = json.loads(line)
            except ValueError:
                continue
            if c.get("start", 0) >= start:
                n += int(c.get("jobs", 0))
    return n


def check_limits(project, args, tests, seeds_per):
    """The reasons this call is not allowed (empty = allowed)."""
    lim = project.rule("run_limits")
    if not lim.get("enabled", True):
        return []
    eda = project.rule("eda")
    why = []
    if args.cmd not in lim.get("commands", []):
        why.append(f"`{args.cmd}` is not in the allowed commands {lim.get('commands')}")
    if getattr(args, "coverage", False) and not lim.get("coverage_runs", True):
        why.append("runs with coverage are not allowed")
    patterns = lim.get("tests") or []
    for t in tests:
        if patterns and not any(fnmatch.fnmatchcase(t, p) for p in patterns):
            why.append(f"test `{t}` is not in the allowed tests {patterns}")
    if seeds_per > int(lim.get("max_seeds_per_test") or seeds_per):
        why.append(f"{seeds_per} seeds per test > max_seeds_per_test {lim['max_seeds_per_test']}")
    jobs = max(1, len(tests) * seeds_per)
    if jobs > int(lim.get("max_jobs_per_call") or jobs):
        why.append(f"{jobs} jobs in one call > max_jobs_per_call {lim['max_jobs_per_call']}")
    if getattr(args, "plusargs", "") and not lim.get("plusargs_allowed", True):
        why.append("extra plusargs are not allowed")
    if lim.get("max_cpus") is not None and int(eda.get("cpus", 1)) > int(lim["max_cpus"]):
        why.append(f"eda cpus {eda.get('cpus')} > max_cpus {lim['max_cpus']}")
    if lim.get("max_mem"):
        want, cap = _mem_gb(eda.get("mem", "0")), _mem_gb(lim["max_mem"])
        if want is not None and cap is not None and want > cap:
            why.append(f"eda mem {eda.get('mem')} > max_mem {lim['max_mem']}")
    if not _in_hours(lim.get("hours", "")):
        why.append(f"runs are allowed only during {lim['hours']}")
    if lim.get("max_jobs_per_day") is not None:
        done = _jobs_today(project)
        if done + jobs > int(lim["max_jobs_per_day"]):
            why.append(f"{done} jobs ran today; {jobs} more would pass max_jobs_per_day "
                       f"{lim['max_jobs_per_day']}")
    return why


def refuse(why):
    JOBS["refused"] = "; ".join(why)
    print("REFUSED by the project's run limits (rule run_limits, set by a human):")
    for w in why:
        print("  - " + w)
    print("Do not try to work around this. Do what fits the limits, or propose a change in "
          "rule_change_requests (rule_id: run_limits) with the reason.")
    return REFUSED


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default=".")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("compile")
    p = sub.add_parser("run")
    p.add_argument("--test", required=True)
    p.add_argument("--seed", type=int)
    p.add_argument("--coverage", action="store_true")
    p.add_argument("--plusargs", default="")
    p = sub.add_parser("regress")
    p.add_argument("--tests", required=True)
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--coverage", action="store_true")
    p.add_argument("--plusargs", default="",
                   help="added to every job of the regression, as with run (e.g. +define+X for a "
                        "configuration: each job compiles its own build)")
    sub.add_parser("coverage")
    args = ap.parse_args(argv)

    project = Project(args.project)
    eda = project.rule("eda")
    runspace = project.path("runspace")
    os.makedirs(os.path.join(runspace, "logs"), exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    if args.cmd in ("compile", "coverage"):
        why = check_limits(project, args, [], 1)
        if why:
            return refuse(why)
        JOBS["count"] = 1
    if args.cmd == "coverage":
        return coverage(project, runspace, stamp)
    if args.cmd != "compile":
        tests = [args.test] if args.cmd == "run" else [t for t in args.tests.split(",") if t]
        seeds_per = 1 if args.cmd == "run" else args.seeds
        why = check_limits(project, args, tests, seeds_per)
        if why:
            return refuse(why)
        JOBS["count"] = len(tests) * seeds_per

    listf, skipped = resolved_filelist(project, runspace)
    if skipped:
        print("note: sub-lists not written yet, skipped: " + ", ".join(skipped))


    jobs = []
    if args.cmd == "compile":
        log = os.path.join(runspace, "logs", f"compile_{stamp}.log")
        extra = ["-elaborate", "-xmlibdirname", "./xcelium_vai_compile", "-l", log]
        jobs.append(Job("compile", sim_args(project, listf, extra), log))
        run_jobs(project, runspace, jobs)
        return report([summarise(project, j, False) for j in jobs])

    for t in tests:
        for i in range(seeds_per):
            seed = args.seed if args.cmd == "run" and args.seed is not None else random.randint(1, 2**31 - 1)
            name = f"{t}_{seed}"
            log = os.path.join(runspace, "logs", f"run_{name}.log")
            extra = [f"+UVM_TESTNAME={t}", "-svseed", str(seed),
                     "-xmlibdirname", f"./xcelium_vai_{name}", "-l", log]
            if getattr(args, "coverage", False):
                extra += shlex.split(eda.get("coverage_flags", "")) + ["-covtest", name]
            if getattr(args, "plusargs", ""):
                extra += shlex.split(args.plusargs)
            jobs.append(Job(name, sim_args(project, listf, extra), log))
    JOBS["runs"] = [j.name for j in jobs]
    run_jobs(project, runspace, jobs)
    results = [summarise(project, j, True) for j in jobs]
    with open(os.path.join(runspace, "logs", f"results_{stamp}.json"), "w") as f:
        json.dump([{k: v for k, v in r.items() if k != "tail"} for r in results], f, indent=2)
    rc = report(results)
    if args.cmd == "regress":
        import cleanup
        cleanup.auto(project)
    return rc


# Options that change the elaborated model: runs that differ in them cannot be merged.
BUILD_OPTS = ("+define+", "-define", "-defparam", "-gpg", "-generic")


def build_config(plusargs):
    """The build options in a call's plusargs, as one sorted string ("" = the default configuration)."""
    out, toks = [], shlex.split(plusargs or "")
    for i, t in enumerate(toks):
        if t.startswith("+define+"):
            out += ["+define+" + d for d in t[len("+define+"):].split("+") if d]
        elif t.lower() in BUILD_OPTS and i + 1 < len(toks):
            out.append(f"{t} {toks[i + 1]}")
    return " ".join(sorted(set(out)))


def _opt(args, name):
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(name + "="):
            return a[len(name) + 1:]
    return ""


def runs_by_config(project, runspace, runs):
    """{configuration: [run dirs]} from the sim journal.

    A call names its runs; an older entry does not, so its runs are found by test name and time."""
    calls = []
    path = project.path(".vai", "sim_calls.jsonl")
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                try:
                    c = json.loads(line)
                except ValueError:
                    continue
                if c.get("cmd") in ("run", "regress") and "--coverage" in c.get("args", []):
                    calls.append(c)
    named = {n: c for c in calls for n in c.get("runs", [])}
    old = [c for c in calls if "runs" not in c]
    out = {}
    for r in runs:
        name = os.path.basename(r)
        call = named.get(name)
        if call is None and old:
            files = [r, os.path.join(runspace, "logs", f"run_{name}.log")] + glob.glob(os.path.join(r, "*"))
            times = [os.path.getmtime(p) for p in files if os.path.exists(p)]
            for c in old:
                tests = (_opt(c["args"], "--test") or _opt(c["args"], "--tests")).split(",")
                if name.rsplit("_", 1)[0] in tests and any(
                        c.get("start", 0) - 1 <= t <= c.get("end", 0) + 1 for t in times):
                    call = c
        key = build_config(_opt(call["args"], "--plusargs")) if call else ""
        out.setdefault(key, []).append(r)
    return out


def coverage(project, runspace, stamp):
    """Merge and report, one imc job per build configuration.

    The default configuration is the project's coverage (REPORTS summary / detail); the others
    are a different model, so each gets a report of its own."""
    eda = project.rule("eda")
    if not eda.get("coverage_tcl_verified"):
        print("note: the eda rule's coverage_tcl has not been verified on this site's tools yet; "
              "if the report fails, raise a rule_change_request for rule 'eda' with the error.")
    runs = sorted(glob.glob(os.path.join(runspace, "cov_work", "scope", "*")))
    runs = [r for r in runs if os.path.isdir(r) and not os.path.basename(r).startswith("vai_merged")]
    if not runs:
        JOBS["error"] = "no coverage runs in runspace/cov_work/scope (run with --coverage first)"
        print(JOBS["error"])
        return 1
    configs = runs_by_config(project, runspace, runs)
    keys = sorted(configs, key=lambda k: (k != "", -len(configs[k]), k))
    if keys[0]:
        print(f"note: no run of the default configuration; the main report is `{keys[0]}`")
    parts = []
    for n, key in enumerate(keys):
        parts.append(_coverage_job(eda, runspace, stamp + (f"_cfg{n}" if n else ""), key, configs[key]))
    JOBS["count"] = len(parts)
    run_jobs(project, runspace, [p["job"] for p in parts])
    for p in parts:
        for path in (p["job"].log, p["summary"], p["detail"]):
            redact_log(project, path)

    for p in parts[1:]:
        if os.path.exists(p["summary"]):
            REPORTS.setdefault("configs", []).append(
                {"config": p["config"], "runs": p["runs"], "path": p["summary"], "sha256": _sha256(p["summary"])})
        else:
            print(f"note: no report for configuration `{p['config']}`: {_coverage_error(project, p['job'])}")
    main_part = parts[0]
    if not os.path.exists(main_part["summary"]):
        JOBS["error"] = _coverage_error(project, main_part["job"])
        print("COVERAGE FAILED, no report: " + JOBS["error"])
        return 1
    JOBS["error"] = ""
    for key in ("summary", "detail"):
        if os.path.exists(main_part[key]):
            REPORTS[key] = {"path": main_part[key], "sha256": _sha256(main_part[key])}
    for p in parts:
        if not os.path.exists(p["summary"]):
            continue
        print(f"=== coverage of {p['runs']} run(s), configuration: {p['config'] or 'default'}")
        with open(p["summary"], errors="replace") as f:
            print(f.read())
        if os.path.exists(p["job"].log):
            with open(p["job"].log, errors="replace") as f:
                for line in f:
                    if "not merged" in line.lower():
                        print("imc: " + line.strip())
        print(f"report: {p['summary']}" + (f"\ndetail: {p['detail']}" if os.path.exists(p["detail"]) else "") + "\n")
    if len(parts) > 1:
        print("The project's coverage is the first report; the other configurations are a different model "
              "and are not merged into it.")
    return 0


def _coverage_job(eda, runspace, stamp, config, runs):
    logs = os.path.join(runspace, "logs")
    rep = os.path.join(logs, f"coverage_{stamp}.txt")
    detail = os.path.join(logs, f"coverage_detail_{stamp}.txt")
    tcl = os.path.join(logs, f"coverage_{stamp}.tcl")
    log = os.path.join(logs, f"imc_{stamp}.log")
    with open(tcl, "w") as f:
        for line in eda.get("coverage_tcl", []):
            f.write(line.replace("{runs}", " ".join(runs)).replace("{merged}", f"vai_merged_{stamp}")
                    .replace("{report}", rep).replace("{detail}", detail) + "\n")
        f.write("exit\n")
    # imc takes one of -batch / -gui / -exec: -exec alone runs the file without a GUI.
    return {"config": config, "runs": len(runs), "summary": rep, "detail": detail,
            "job": Job("coverage", ["-exec", tcl, "-logfile", log], log, tool=eda.get("imc") or "imc")}


def _coverage_error(project, job):
    if job.launch_error:
        return job.launch_error
    if not os.path.exists(job.log):
        return f"imc wrote no log ({job.log}). The launcher said: {job.launch_out.strip()[-500:] or 'nothing'}"
    with open(job.log, errors="replace") as f:
        tail = "\n".join(f.read().splitlines()[-40:])
    return f"imc made no report; end of {job.log}:\n{tail}"


REPORTS = {}  # reports this call produced, journaled with their hash


def _sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def journal(argv, rc, started):
    """Append this call to .vai/sim_calls.jsonl: the supervisor checks claims against it."""
    try:
        args = list(argv if argv is not None else sys.argv[1:])
        root = "."
        if "--project" in args:
            root = args[args.index("--project") + 1]
        path = os.path.join(os.path.abspath(root), ".vai", "sim_calls.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        cmd = next((a for a in args if a in ("compile", "run", "regress", "coverage")), "?")
        with open(path, "a") as f:
            f.write(json.dumps({"start": started, "end": time.time(), "cmd": cmd,
                                "args": args, "rc": rc, "reports": REPORTS,
                                "jobs": JOBS["count"], "refused": JOBS["refused"],
                                "error": JOBS["error"][:4000], "runs": JOBS["runs"]}) + "\n")
    except Exception:
        pass


def _main_journaled(argv=None):
    started = time.time()
    rc = 1
    try:
        rc = main(argv)
        return rc
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 1
        raise
    finally:
        journal(argv, rc, started)
        refresh_pages(argv)


def refresh_pages(argv):
    """After `coverage`, the static dashboard shows the new numbers at once. While an agent runs, the
    manager rewrites the pages itself when that run ends."""
    args = list(argv if argv is not None else sys.argv[1:])
    if "coverage" not in args:
        return
    try:
        from state import State
        project = Project(args[args.index("--project") + 1] if "--project" in args else ".")
        state = State(project)
        if not state.d.get("active"):
            state.write_pages()
    except (Exception, SystemExit) as e:   # a page must never fail the coverage step
        print(f"(dashboard not updated: {e})")


if __name__ == "__main__":
    sys.exit(_main_journaled())
