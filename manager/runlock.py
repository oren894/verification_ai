"""One runner per project: `.vai/runner.lock`.

The lock holds who runs the pipeline (grid JOB_ID, host, pid, start time) and what it
does now (running an agent, waiting for the engineer, queued in the grid). `run` and
`submit` refuse while the holder is alive; a dead holder's lock is taken over with a
warning. Liveness: the pid, when the lock is on this host; else `qstat -j JOB_ID`.
"""

import json
import os
import socket
import subprocess
import time

HELD = {"path": None, "token": None}   # the lock this process holds
REFUSED = 5                             # exit code when another runner is alive


def lock_path(project):
    return project.vai_dir("runner.lock")


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def read(project):
    try:
        with open(lock_path(project)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write(path, data):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, TypeError, ValueError):
        return False
    return True


def job_alive(job_id):
    """True / False from qstat; None when qstat cannot tell (not installed, timed out)."""
    try:
        r = subprocess.run(["qstat", "-j", str(job_id)], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.returncode == 0


def alive(lock):
    """(alive, how we know). A lock we cannot check is taken as alive: never run twice."""
    if not lock:
        return False, "no lock"
    host = socket.gethostname()
    if lock.get("pid") and lock.get("host") == host:
        if pid_alive(lock["pid"]):
            return True, f"pid {lock['pid']} runs on {host}"
        if not lock.get("job_id"):
            return False, f"pid {lock['pid']} no longer runs on {host}"
    if lock.get("job_id"):
        ok = job_alive(lock["job_id"])
        if ok is None:
            return True, f"cannot check job {lock['job_id']} (qstat unavailable)"
        return ok, f"job {lock['job_id']} {'is in the grid' if ok else 'is no longer in the grid (qstat)'}"
    return True, f"pid {lock.get('pid')} on {lock.get('host')}: another host and no job id, cannot check"


def describe(lock):
    if not lock:
        return "none"
    job = f"job {lock['job_id']}" if lock.get("job_id") else "no grid job"
    return (f"{lock.get('state', 'running')} since {lock.get('since') or lock.get('start')} — {job}, "
            f"host {lock.get('host')}, pid {lock.get('pid')}")


def acquire(project, mode="run"):
    """Take the lock or exit with REFUSED. A queued lock written by `submit` for this very
    job (same JOB_ID) is ours; a dead holder's lock is taken over with a warning."""
    path = lock_path(project)
    job_id = os.environ.get("JOB_ID") or None
    me = {"job_id": job_id, "host": socket.gethostname(), "pid": os.getpid(), "start": now(),
          "mode": mode, "state": "running", "since": now(), "agent": None, "waiting_for": []}
    me["token"] = f"{me['host']}:{me['pid']}:{time.time()}"
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        with os.fdopen(fd, "w") as f:
            json.dump(me, f, indent=1)
    except FileExistsError:
        old = read(project)
        if old and job_id and old.get("job_id") == job_id:
            pass  # the lock `submit` wrote for this job
        else:
            live, why = alive(old)
            if live:
                raise SystemExit(f"Another runner holds {path}: {describe(old)} ({why}).\n"
                                 f"Not starting a second one. If it is really gone, delete the lock file.")
            print(f"WARNING: taking over a dead runner lock ({describe(old)}; {why}).", flush=True)
        _write(path, me)
    if (read(project) or {}).get("token") != me["token"]:
        raise SystemExit(f"Another runner took {path} at the same moment; not starting.")
    HELD.update(path=path, token=me["token"])
    return me


def update(**fields):
    """Change what the held lock says (no-op when this process holds no lock)."""
    path = HELD["path"]
    if not path:
        return
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return
    if data.get("token") != HELD["token"]:
        return
    data.update(fields)
    _write(path, data)


def release():
    path = HELD["path"]
    if not path:
        return
    try:
        with open(path) as f:
            data = json.load(f)
        if data.get("token") == HELD["token"]:
            os.remove(path)
    except (OSError, ValueError):
        pass
    HELD.update(path=None, token=None)


def write_queued(project, job_id, mode):
    """`submit` reserves the lock for the job it queued, so a second submit is refused."""
    _write(lock_path(project), {"job_id": str(job_id), "host": socket.gethostname(), "pid": None,
                                "start": now(), "mode": mode, "state": "queued", "since": now(),
                                "agent": None, "waiting_for": [], "token": f"queued:{job_id}"})


_CACHE = {}


def status(project, max_age_s=20):
    """For the dashboard: the lock and whether its holder lives (qstat results cached)."""
    lock = read(project)
    if not lock:
        return None, False, "no runner"
    key = (lock.get("token"), lock.get("job_id"), lock.get("pid"))
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < max_age_s:
        return lock, hit[1], hit[2]
    live, why = alive(lock)
    _CACHE.clear()
    _CACHE[key] = (time.time(), live, why)
    return lock, live, why
