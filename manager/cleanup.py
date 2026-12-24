"""Run space cleaner: keeps `runspace/` small without losing anything the team or you still need.

A plain program, not an agent: it deletes only files it recognises, only inside the project's
runspace, never follows links, and never touches anything young enough to belong to a job that may
still run. What it keeps:

- the newest `keep_runs_per_test` passing runs of every test (log), and every failing run that is
  newer than `keep_failed_days` or that a bug or an open failure points at;
- the newest `keep_reports` compile logs, results files and coverage reports;
- waveforms newer than `waves_keep_days`;
- the newest compiled library (`xcelium_vai_compile`), the run-job script and its output,
  the file list, and the coverage database (`cov_work`, unless asked with coverage_keep_days).

What goes: the per-run simulator libraries (`xcelium_vai_<test>_<seed>/`, the big part) of every
finished run, old passing logs, old reports, old waveforms, simulator history and scratch files.

    vmanager.py clean [--dry-run]       # what it would remove, and the space freed
    automatic after every regression, when the `cleanup` rule's `auto` is on
"""

import glob
import json
import os
import re
import shutil
import time

RUN_LOG = re.compile(r"^run_(?P<test>.+)_(?P<seed>\d+)\.log$")
RUN_LIB = re.compile(r"^xcelium_vai_(?!compile$)(?P<name>.+)$")
STAMPED = ("compile_*.log", "results_*.json", "coverage_*.txt", "coverage_detail_*.txt",
           "coverage_*.tcl", "imc_*.log")
WAVES = ("*.shm", "*.vcd", "*.fsdb", "*.trn", "*.dsn", "waves*")
SCRATCH = ("xrun.history", "xrun.key", "xrun.log", ".simvision", "irun.history", "*.diag",
           "xcelium.d", "INCA_libs", "*.err")
NEVER = ("vai_run_job.sh", "vai_run_job.out", "cov_work", "logs", "xcelium_vai_compile")


def _size(path):
    if os.path.islink(path):
        return 0
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for root, dirs, files in os.walk(path, followlinks=False):
        for f in files:
            fp = os.path.join(root, f)
            if not os.path.islink(fp):
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    pass
    return total


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} TB"


def _failed_runs(runspace):
    """Run names that failed in any results file."""
    bad = set()
    for p in glob.glob(os.path.join(runspace, "logs", "results_*.json")):
        try:
            with open(p) as f:
                for r in json.load(f):
                    if r.get("result", r.get("status")) != "pass" and r.get("name"):
                        bad.add(r["name"])
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return bad


def _pinned(state):
    """Logs that a bug or a failure still points at: never removed."""
    keep = set()
    if state is None:
        return keep
    for b in state.d.get("bugs", []):
        if b.get("log"):
            keep.add(os.path.basename(b["log"]))
        for r in b.get("runs") or []:
            keep.add(f"run_{r}.log")
    for st in state.d.get("stages", {}).values():
        for f in (st.get("failures") or []) if isinstance(st, dict) else []:
            if isinstance(f, dict) and f.get("log"):
                keep.add(os.path.basename(f["log"]))
    return keep


def plan(project, state=None, now=None):
    """[(path, bytes, why)] to remove, and the run space's total size."""
    cfg = project.rule("cleanup")
    runspace = os.path.realpath(project.path("runspace"))
    if not os.path.isdir(runspace):
        return [], 0
    now = now or time.time()
    min_age = float(cfg.get("min_age_minutes", 30)) * 60
    keep_n = int(cfg.get("keep_runs_per_test", 2))
    keep_failed = float(cfg.get("keep_failed_days", 7)) * 86400
    keep_reports = int(cfg.get("keep_reports", 10))
    waves_days = float(cfg.get("waves_keep_days", 2)) * 86400
    cov_days = cfg.get("coverage_keep_days")
    out = []

    def old(p, age=min_age):
        try:
            return now - os.lstat(p).st_mtime > age
        except OSError:
            return False

    def add(p, why):
        real = os.path.realpath(p)
        if os.path.islink(p) or not (real == runspace or real.startswith(runspace + os.sep)) or real == runspace:
            return
        if os.path.basename(p) in NEVER and os.path.dirname(real) == runspace:
            return
        out.append((p, _size(p), why))

    # 1. per-run simulator libraries of finished runs (the bulk of the space)
    for name in os.listdir(runspace):
        p = os.path.join(runspace, name)
        if RUN_LIB.match(name) and os.path.isdir(p) and old(p):
            add(p, "simulator library of a finished run")
    # 2. run logs: newest keep_n passing per test; failing ones while young or pinned
    logs = os.path.join(runspace, "logs")
    failed = _failed_runs(runspace)
    pinned = _pinned(state)
    by_test = {}
    if os.path.isdir(logs):
        for name in os.listdir(logs):
            m = RUN_LOG.match(name)
            if m:
                p = os.path.join(logs, name)
                by_test.setdefault(m.group("test"), []).append((os.lstat(p).st_mtime, name, p))
    for test, runs in by_test.items():
        runs.sort(reverse=True)
        passing = 0
        for mtime, name, p in runs:
            run = name[4:-4]
            if name in pinned or not old(p):
                continue
            if run in failed:
                if now - mtime > keep_failed:
                    add(p, f"failing run older than {cfg.get('keep_failed_days', 7)} days")
                continue
            passing += 1
            if passing > keep_n:
                add(p, f"passing run (keeping the newest {keep_n} of {test})")
    # 3. stamped reports: the newest keep_reports of each kind
    for pat in STAMPED:
        files = sorted(glob.glob(os.path.join(logs, pat)), key=lambda p: os.lstat(p).st_mtime, reverse=True)
        for p in files[keep_reports:]:
            if old(p) and os.path.basename(p) not in pinned:
                add(p, "old report")
    # 4. waveforms and simulator scratch, anywhere at the top of runspace
    for pat in WAVES:
        for p in glob.glob(os.path.join(runspace, pat)):
            if old(p, max(min_age, waves_days)):
                add(p, "old waveform")
    for pat in SCRATCH:
        for p in glob.glob(os.path.join(runspace, pat)):
            if old(p):
                add(p, "simulator scratch")
    # 5. coverage of old runs, only when asked
    if cov_days not in (None, "", 0):
        for p in glob.glob(os.path.join(runspace, "cov_work", "scope", "*")):
            if old(p, float(cov_days) * 86400):
                add(p, f"coverage of a run older than {cov_days} days")
    seen, uniq = set(), []
    for item in out:
        if item[0] not in seen:
            seen.add(item[0])
            uniq.append(item)
    return uniq, _size(runspace)


def clean(project, state=None, dry_run=False, quiet=False):
    """Remove what plan() lists. Returns (count, bytes freed, total before)."""
    items, total = plan(project, state)
    freed = 0
    for p, size, why in items:
        if not quiet:
            print(f"{'would remove' if dry_run else 'removed'}  {human(size):>9}  "
                  f"{os.path.relpath(p, project.root)}  ({why})")
        if dry_run:
            freed += size
            continue
        try:
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
            else:
                os.remove(p)
            freed += size
        except OSError as e:
            if not quiet:
                print(f"  could not remove: {e}")
    if not quiet:
        print(f"\nrun space {human(total)}; {'would free' if dry_run else 'freed'} {human(freed)} "
              f"({len(items)} item(s))")
    if not dry_run and state is not None and items:
        state.d["last_cleanup"] = {"when": time.strftime("%Y-%m-%d %H:%M"), "items": len(items),
                                   "freed": freed, "before": total}
        state.save()
    return len(items), freed, total


def auto(project):
    """After a regression: clean quietly when the rule says so; never fail the caller."""
    try:
        cfg = project.rule("cleanup")
        if not cfg.get("enabled", True) or not cfg.get("auto", True):
            return
        from state import State
        try:
            state = State(project)
        except Exception:
            state = None
        n, freed, _ = clean(project, state, quiet=True)
        if n:
            print(f"note: run space cleaned, {n} item(s), {human(freed)} freed (cleanup rule)")
    except Exception as e:     # cleaning must never break a simulation result
        print(f"note: run space cleanup skipped ({e})")
