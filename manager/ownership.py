"""File ownership guard: snapshot before an agent runs, revert after.

The prompt tells an agent which files it owns, but the guarantee comes from
here: every change outside the agent's globs is undone and reported.
"""

import fnmatch
import os

# Scratch and tool output: never owned, never reverted.
EXCLUDED_DIRS = {".git", ".vai", "runspace", "xcelium.d", "cov_work", "__pycache__", "waves.shm"}
EXCLUDED_FILES = {"vai_dashboard.html", "vai_dashboard.html.tmp"}
# Written by the manager itself (may happen while an agent runs): never reverted.
EXCLUDED_PATHS = {"site/data/facts.js", "site/data/facts.js.tmp",
                  "site/agents.html", "site/agents.html.tmp",
                  "site/data/vai-theme.css", "site/data/vai-theme.css.tmp",
                  "site/data/agents_frag.js", "site/data/agents_frag.js.tmp"}
MAX_FILE_BYTES = 20 * 1024 * 1024


def _walk(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for name in filenames:
            if name in EXCLUDED_FILES:
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if rel in EXCLUDED_PATHS:
                continue
            yield rel, full


def snapshot(root):
    snap = {}
    for rel, full in _walk(root):
        try:
            if os.path.getsize(full) > MAX_FILE_BYTES:
                continue
            with open(full, "rb") as f:
                snap[rel] = f.read()
        except OSError:
            continue
    return snap


def owned(rel, patterns):
    return any(fnmatch.fnmatchcase(rel, p.replace("**", "*")) for p in patterns)


def enforce(root, before, patterns):
    """Revert every change outside `patterns`. Returns (allowed, violations)."""
    after = {}
    for rel, full in _walk(root):
        try:
            if os.path.getsize(full) > MAX_FILE_BYTES:
                continue
            with open(full, "rb") as f:
                after[rel] = f.read()
        except OSError:
            continue

    allowed, violations = [], []
    for rel in sorted(set(before) | set(after)):
        old, new = before.get(rel), after.get(rel)
        if old == new:
            continue
        kind = "created" if old is None else "deleted" if new is None else "modified"
        if owned(rel, patterns):
            allowed.append((rel, kind))
            continue
        full = os.path.join(root, rel)
        if old is None:
            os.remove(full)
        else:
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as f:
                f.write(old)
        violations.append((rel, kind))
    return allowed, violations
