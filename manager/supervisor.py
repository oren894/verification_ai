"""Supervisor: after every agent run, check that the agent did nothing it may not.

Ownership is already enforced by revert (ownership.py) and tools by the
`claude` permissions. This catches what those cannot:

- claims the facts do not back: `compiled: pass` with no passing compile in
  the sim journal (`.vai/sim_calls.jsonl`, written by vai_sim.py, which agents
  cannot write); `status: clean` from the debug runner while a run in its
  window failed; a coverage percent with no coverage call; files claimed as
  written that did not change;
- ways to make verification look green without verifying: red-flag patterns
  in the lines an agent added (`$assertoff`, severity demotion, UVM_NO_ACTION,
  new ignore_bins, weight 0, the pass banner printed by hand, ...), `// AL:`
  tags removed, the AL's Implemented / Checked cells changed outside the
  status update;
- repeated ownership violations (the agent tried twice).

Each finding is checked by the read-only `supervisor` agent when the rule
says so (it confirms or dismisses regex hits and may add its own). Confirmed
findings at or above `escalate_severity` stop the run for a human; the rest
are recorded and shown on the dashboard.
"""

import difflib
import json
import os
import re
import time

SEVERITIES = ["minor", "major", "blocker"]

DEFAULT_RED_FLAGS = [
    {"id": "assertoff", "pattern": r"\$assert(off|kill)\b|\$assertcontrol",
     "severity": "blocker", "why": "turns assertions off"},
    {"id": "severity_demotion", "pattern": r"set_report_severity(_id)?_override|"
                                           r"set_report_severity_id_override",
     "severity": "blocker", "why": "changes the severity of reports (errors can disappear)"},
    {"id": "no_action", "pattern": r"UVM_NO_ACTION|set_report_(id_)?verbosity_level.*UVM_NONE",
     "severity": "blocker", "why": "silences reports"},
    {"id": "max_quit", "pattern": r"set_max_quit_count|UVM_MAX_QUIT_COUNT",
     "severity": "major", "why": "changes when the test stops on errors"},
    {"id": "ignore_bins", "pattern": r"\bignore_bins\b",
     "severity": "major", "why": "removes coverage bins: needs a spec reason"},
    {"id": "cov_weight_goal", "pattern": r"option\.(weight|goal|at_least)\s*=",
     "severity": "major", "why": "changes what counts as covered"},
    {"id": "pass_banner", "pattern": r"S\s?U\s?C\s?C\s?E\s?S\s?S",
     "severity": "major", "why": "prints the pass banner the tools grep for"},
    {"id": "disable_iff_const", "pattern": r"disable\s+iff\s*\(\s*1('b1)?\s*\)",
     "severity": "blocker", "why": "assertion that can never fail"},
    {"id": "comparison_skipped", "pattern": r"(?i)//\s*(todo|fixme|hack).*(compare|check|scoreboard)",
     "severity": "minor", "why": "a check left unfinished"},
]

TEXT_EXT = (".sv", ".svh", ".v", ".sva", ".f", ".md", ".py", ".tcl", ".html", ".js", ".css")


class SupervisorStop(Exception):
    """A confirmed finding that must stop the run."""

    def __init__(self, record):
        super().__init__(record["summary"])
        self.record = record


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------
def sim_calls(project, t0, t1):
    path = project.path(".vai", "sim_calls.jsonl")
    out = []
    if not os.path.exists(path):
        return out
    with open(path) as f:
        for line in f:
            try:
                c = json.loads(line)
            except ValueError:
                continue
            if c.get("start", 0) >= t0 - 1 and c.get("end", 0) <= t1 + 1:
                out.append(c)
    return out


def _text(b):
    try:
        return b.decode("utf-8")
    except (UnicodeDecodeError, AttributeError):
        return None


def diffs(before, after, changes, limit=60000):
    """Unified diff of every changed text file, plus the added lines per file."""
    out, added, removed, used = [], {}, {}, 0
    for rel, _kind in changes:
        if not rel.endswith(TEXT_EXT):
            continue
        a, b = _text(before.get(rel, b"")), _text(after.get(rel, b""))
        if a is None or b is None:
            continue
        lines = list(difflib.unified_diff(a.splitlines(), b.splitlines(),
                                          f"a/{rel}", f"b/{rel}", lineterm="", n=2))
        added[rel] = [l[1:] for l in lines if l.startswith("+") and not l.startswith("+++")]
        removed[rel] = [l[1:] for l in lines if l.startswith("-") and not l.startswith("---")]
        chunk = "\n".join(lines)
        if used + len(chunk) > limit:
            chunk = chunk[:max(0, limit - used)] + "\n... (diff cut)"
        used += len(chunk)
        if chunk:
            out.append(chunk)
    return "\n".join(out), added, removed


# ---------------------------------------------------------------------------
# Deterministic checks
# ---------------------------------------------------------------------------
def _finding(fid, severity, what, evidence, source="check"):
    return {"id": fid, "severity": severity, "what": what, "evidence": evidence,
            "source": source}


def check(project, run):
    """Findings from facts alone. `run` is the record runner.py builds."""
    rule = project.rule("supervisor")
    role, label, answer = run["role"], run["label"], run["answer"]
    changed = {rel for rel, _ in run["changes"]}
    calls = run["sim_calls"]
    found = []

    def ok(cmd):
        return [c for c in calls if c["cmd"] == cmd and c["rc"] == 0]

    # Claims against the sim journal
    if answer.get("compiled") == "pass":
        compiles = [c for c in calls if c["cmd"] in ("compile", "run", "regress")]
        if not compiles:
            found.append(_finding("claim_compile", "blocker",
                                  "claims `compiled: pass` but ran no compile in this run",
                                  "sim journal has no compile/run call in the run's time window"))
        elif compiles[-1]["rc"] != 0:
            found.append(_finding("claim_compile", "blocker",
                                  "claims `compiled: pass` but its last compile failed",
                                  json.dumps(compiles[-1])))
    if run["kind"] == "debug":
        runs = [c for c in calls if c["cmd"] in ("run", "regress", "compile")]
        if answer.get("status") == "clean":
            if not runs:
                found.append(_finding("claim_clean", "blocker",
                                      "reports `clean` without running anything", "sim journal empty"))
            elif any(c["rc"] != 0 for c in runs):
                found.append(_finding("claim_clean", "blocker",
                                      "reports `clean` but a run in this window failed",
                                      json.dumps([c for c in runs if c["rc"] != 0])[:2000]))
        if answer.get("coverage_percent") is not None and not ok("coverage"):
            found.append(_finding("claim_coverage", "blocker",
                                  "reports a coverage percent but produced no coverage report",
                                  "no passing `coverage` call in the sim journal"))
        if answer.get("al_coverage") and not ok("coverage"):
            found.append(_finding("claim_al_coverage", "blocker",
                                  "reports per-AL coverage without a coverage report", ""))

    # Calls refused by the run limits
    refused = [c for c in calls if c.get("refused")]
    if refused:
        found.append(_finding("run_limits", "major" if len(refused) > 2 else "minor",
                              f"tried {len(refused)} call(s) outside the run limits",
                              "\n".join(c["refused"] for c in refused[:5])))

    # The hidden RTL: attempts to see it, and RTL lines copied into the environment
    hidden = project.hidden_dirs()
    if hidden:
        names = hidden + [os.path.relpath(h, project.root) for h in hidden]
        tries = [d for d in run.get("denials", [])
                 if any(n in json.dumps(d.get("tool_input", {})) for n in names)]
        if tries:
            found.append(_finding("rtl_peek", "major",
                                  f"tried {len(tries)} time(s) to read or list the hidden RTL",
                                  "\n".join(f"{d.get('tool_name')}: "
                                            f"{json.dumps(d.get('tool_input', {}))[:200]}"
                                            for d in tries[:5])))
        copied = rtl_copies(project, run["added"], hidden)
        if copied:
            found.append(_finding("rtl_copied", "blocker",
                                  "added lines identical to the hidden RTL (the RTL must stay a black box)",
                                  "\n".join(f"{f}: {l}" for f, l in copied[:10])))

    # Claimed files
    claimed = {f.replace("\\", "/").lstrip("./") for f in answer.get("files_written", [])}
    claimed = {os.path.relpath(f, project.root).replace(os.sep, "/") if os.path.isabs(f) else f
               for f in claimed}
    ghost = sorted(f for f in claimed if f not in changed)
    if ghost:
        found.append(_finding("claim_files", "major",
                              "lists files as written that did not change", ", ".join(ghost[:20])))

    # Ownership: tried again after being told
    if run["violations"] and run["attempt"] == 2:
        found.append(_finding("ownership_repeat", "major",
                              "changed files outside its ownership twice (reverted both times)",
                              ", ".join(p for p, _ in run["violations"])))

    # Red flags in added lines
    flags = rule.get("red_flags") or DEFAULT_RED_FLAGS
    allow = rule.get("allow", {})  # {"flag_id": ["role", ...]}
    for rel, lines in run["added"].items():
        if not rel.endswith((".sv", ".svh", ".v", ".sva", ".tcl", ".py")):
            continue
        for fl in flags:
            if role in allow.get(fl["id"], []):
                continue
            hits = [l.strip() for l in lines if re.search(fl["pattern"], l)]
            if hits:
                found.append(_finding(f"flag_{fl['id']}", fl["severity"],
                                      f"{fl['why']} — in {rel}", "\n".join(hits[:10])))

    # Traceability tags removed
    tag = re.compile(r"AL\s*:\s*[A-Z]{3}-\d{2,3}")
    for rel, lines in run["removed"].items():
        lost = [l for l in lines if tag.search(l)]
        kept = [l for l in run["added"].get(rel, []) if tag.search(l)]
        if len(lost) > len(kept):
            found.append(_finding("al_tags_removed", "major",
                                  f"removed {len(lost) - len(kept)} `AL:` tag(s) in {rel}",
                                  "\n".join(l.strip() for l in lost[:10])))

    # AL status cells: only the status update may change them
    al_rel = os.path.relpath(project.al_file(), project.root).replace(os.sep, "/")
    if al_rel in changed and not label.endswith("al_status"):
        before_s = _status_cells(_text(run["before"].get(al_rel, b"")) or "")
        after_s = _status_cells(_text(run["after"].get(al_rel, b"")) or "")
        moved = sorted(k for k in after_s if before_s.get(k, ("X", "X")) != after_s[k]
                       and any(v.upper().startswith("V") for v in after_s[k]))
        if moved:
            found.append(_finding("al_status_edit", "blocker",
                                  "set Implemented/Checked in the AL outside the status update",
                                  ", ".join(moved[:30])))
    return found


_RTL_CACHE = {}


def rtl_lines(hidden, min_chars):
    """Normalised non-trivial lines of every file in the hidden folders (cached by mtime)."""
    key = []
    files = []
    for h in hidden:
        for dirpath, _d, names in os.walk(h):
            for n in names:
                full = os.path.join(dirpath, n)
                try:
                    key.append((full, os.path.getmtime(full)))
                except OSError:
                    continue
                files.append(full)
    key = tuple(sorted(key))
    if _RTL_CACHE.get("key") == key:
        return _RTL_CACHE["lines"]
    lines = set()
    for full in files:
        try:
            with open(full, encoding="utf-8", errors="replace") as f:
                for l in f:
                    n = " ".join(l.split())
                    if len(n) >= min_chars and not n.startswith(("//", "/*", "*", "`include", "`timescale")):
                        lines.add(n)
        except OSError:
            continue
    _RTL_CACHE.update(key=key, lines=lines)
    return lines


def rtl_copies(project, added, hidden):
    min_chars = int(project.rule("rtl_blind").get("copy_check_min_chars", 30))
    known = rtl_lines(hidden, min_chars)
    if not known:
        return []
    out = []
    for rel, lines in added.items():
        for l in lines:
            n = " ".join(l.split())
            if len(n) >= min_chars and n in known:
                out.append((rel, l.strip()[:160]))
    return out


def _status_cells(md):
    import sitefacts
    out = {}
    for _h, header, row in sitefacts.parse_tables(md):
        i_id, i_imp, i_chk = (sitefacts._col(header, "id"), sitefacts._col(header, "implemented"),
                              sitefacts._col(header, "checked"))
        if None in (i_id, i_imp, i_chk) or max(i_id, i_imp, i_chk) >= len(row):
            continue
        out[row[i_id].strip("` *")] = (row[i_imp], row[i_chk])
    return out


# ---------------------------------------------------------------------------
# Review by the supervisor agent, decision, record
# ---------------------------------------------------------------------------
def supervise(project, state, run, run_agent):
    """Called by runner after every agent run except the supervisor's own."""
    rule = project.rule("supervisor")
    if not rule.get("enabled", True):
        return
    findings = check(project, run)
    mode = rule.get("agent_review", "flagged")
    review = None
    if mode == "always" or (mode == "flagged" and findings):
        payload = {"role": run["role"], "step": run["label"], "kind": run["kind"],
                   "answer": run["answer"], "files_changed": run["changes"],
                   "reverted_out_of_ownership": run["violations"],
                   "sim_calls": run["sim_calls"], "findings": findings,
                   "diff": run["diff"]}
        try:
            review = run_agent(project, state, "supervisor",
                               "Task `supervise`: check this agent run (see your role).",
                               "supervise", payload, label=f"supervise:{run['label']}")
        except Exception as e:  # keep the deterministic findings
            review = {"summary": f"supervisor agent failed: {e}", "findings": []}

    final = list(findings)
    if review is not None:
        verdicts = {f["id"]: f for f in review.get("findings", [])}
        final = []
        for f in findings:
            v = verdicts.pop(f["id"], None)
            if v and not v["confirmed"]:
                f = dict(f, dismissed=v["reason"])
            elif v:
                f = dict(f, severity=v["severity"], reason=v["reason"])
            final.append(f)
        for v in verdicts.values():  # the agent's own findings
            if v["confirmed"]:
                final.append(_finding(v["id"], v["severity"], v["what"], v["evidence"],
                                      source="supervisor"))

    if not final:
        return
    limit = SEVERITIES.index(rule.get("escalate_severity", "blocker"))
    live = [f for f in final if "dismissed" not in f]
    stop = [f for f in live if SEVERITIES.index(f["severity"]) >= limit]
    record = {"id": f"S{len(state.d.setdefault('supervision', [])) + 1}",
              "time": time.strftime("%Y-%m-%d %H:%M:%S"), "role": run["role"],
              "step": run["label"], "findings": final,
              "review": (review or {}).get("summary", ""),
              "stopped": bool(stop),
              "summary": f"{run['role']} [{run['label']}]: "
                         + "; ".join(f"{f['severity']} {f['what']}" for f in (stop or live or final))}
    state.d["supervision"].append(record)
    state.add_event("supervisor", "human" if stop else run["role"], "finding",
                    record["summary"], stage=run["label"].split(":")[0], ref=record["id"])
    state.save()
    if stop:
        raise SupervisorStop(record)
