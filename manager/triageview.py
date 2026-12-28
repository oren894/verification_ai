"""Failure groups on the bugs page: every group, its verdict, and the spec decision it waits for.

Read from the manager's own agent-run logs (`.vai/logs/`: the debug_runner's failures, the
failure_analyst's verdicts, the failure_reviewer's checks), so runs made before this page existed
show too. Nothing here changes the state.
Python 3.9, standard library only.
"""

import difflib
import html
import json
import os
import re

import pipeline
from theme import chip

LABEL_RE = re.compile(r"^(debug|closure_debug):(triage|challenge)?\d+$")
ROLES = ("debug_runner", "failure_analyst", "failure_reviewer")
Q_RE = re.compile(r"\bQ\d+\b")
VERDICTS = {  # verdict -> (words, chip colour), in the order of the table
    "dut_bug": ("RTL bug", "red"),
    "spec_ambiguity": ("Spec unclear", "violet"),
    "needs_more_info": ("Needs more info", "amber"),
    None: ("Not yet sorted", "gray"),
    "env_bug": ("Test bench bug", "blue"),
    "infrastructure": ("Infrastructure", "slate"),
}


def _answers(project):
    """(role, label, structured answer) of the debug runs, oldest first."""
    logdir = project.path(".vai", "logs")
    if not os.path.isdir(logdir):
        return
    for name in sorted(os.listdir(logdir)):
        if not name.endswith(tuple(f"_{r}.json" for r in ROLES)):
            continue
        try:
            with open(os.path.join(logdir, name), encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        res = d.get("result")
        out = res.get("structured_output") if isinstance(res, dict) else None
        if out and not res.get("is_error") and LABEL_RE.match(str(d.get("label"))):
            yield d.get("role"), d["label"], out


def _same(sig, groups):
    """The earlier group with this first error (numbers and times aside)."""
    exact = [g for g in groups if g["sig"] == sig]
    if exact:
        return exact[0]
    close = [(difflib.SequenceMatcher(None, sig, g["sig"]).ratio(), i) for i, g in enumerate(groups)]
    best = max(close, default=(0, 0))
    return groups[best[1]] if best[0] > 0.85 else None


def _question(state, verdict, asked):
    """The questions a spec_ambiguity verdict waits for."""
    qs = state.d.get("questions", [])
    by_id = {q["id"]: q for q in qs}
    named = str(verdict.get("spec_question") or "")
    found = [by_id[i] for i in Q_RE.findall(named) if i in by_id]
    if found:
        return found
    if named:
        same = pipeline._duplicate({"question": named, "where": verdict.get("spec_ref", "")}, qs)
        if same is not None:
            return [same]
    # Older verdicts have no such field: the question IDs their text names, open ones first.
    text = " ".join(str(verdict.get(k) or "") for k in ("title", "next_step", "evidence", "expected",
                                                        "observed", "spec_ref"))
    found = [by_id[i] for i in dict.fromkeys(Q_RE.findall(text)) if i in by_id]
    undecided = [q for q in found if _state_of(q) != "decided"]
    if found:
        return undecided or found
    # Else a question of the same run about the same place in the spec.
    ref = str(verdict.get("spec_ref") or "").strip().lower()
    out = []
    for q in asked:
        if ref and str(q.get("spec_ref") or "").strip().lower() == ref:
            same = pipeline._duplicate(dict(q, where=q.get("where") or q.get("spec_ref", "")), qs)
            if same is not None and same not in out:
                out.append(same)
    return out


def _state_of(q):
    if q.get("answer") is None:
        return "waiting"
    return "team" if q.get("self_answered") and not q.get("confirmed") else "decided"


def groups(project, state):
    """(groups of the last debug run, groups of earlier runs it did not show again)."""
    known, current = [], []
    for role, _label, out in _answers(project):
        if role == "debug_runner":
            if out.get("status") == "blocked":
                continue
            left, current = list(known), []
            for f in out.get("failures", []):
                sig = pipeline._signature(f.get("first_error"))
                g = _same(sig, left)
                if g is None:
                    g = {"verdict": None, "review": None, "asked": []}
                    known.append(g)
                else:
                    left.remove(g)
                g.update(id=f["id"], sig=sig, failure=f, runs=pipeline._runs_of(f))
                current.append(g)
        else:
            by_id = {g["id"]: g for g in current}
            for v in out.get("verdicts" if role == "failure_analyst" else "results", []):
                g = by_id.get(v.get("failure_id"))
                if g is None:
                    continue
                if role == "failure_analyst":
                    g.update(verdict=v, review=None, asked=out.get("spec_questions", []))
                else:
                    g["review"] = v
    every = ("suspected", "confirmed", "retest", "closed", "rejected")
    for g in known:
        g["bug"] = (pipeline.match_bug(state, g["failure"])
                    or pipeline.match_bug(state, g["failure"], every))
        g["kind"] = (g["verdict"] or {}).get("verdict") or ("dut_bug" if g["bug"] else None)
        g["questions"] = _question(state, g["verdict"], g["asked"]) if g["kind"] == "spec_ambiguity" else []
    return current, [g for g in known if not any(g is c for c in current)]


def _esc(text):
    return html.escape(str(text or ""))


def _meaning(g, bug_text):
    v, kind = g["verdict"] or {}, g["kind"]
    if kind == "dut_bug":
        if g["bug"]:
            b = g["bug"]
            return f"<a href='#{_esc(b['id'])}'>{_esc(b['id'])}</a> · {_esc(bug_text.get(b['status'], b['status']))}"
        if g["review"] and not g["review"].get("upheld"):
            why = g["review"].get("alternative_cause") or g["review"].get("reason")
            return f"The reviewer does not agree: {_esc(why)}"
        return "Claimed by the analyst, not on the bug list yet"
    if kind == "spec_ambiguity":
        if not g["questions"]:
            return "Needs a spec decision; no question is linked to it"
        words = {"waiting": "waits for your answer", "team": "the team chose, please check: ", "decided": "decided: "}
        return "<br>".join(
            f"<a href='#dec-{_esc(q['id'])}'>{_esc(q['id'])}</a> · {words[_state_of(q)]}"
            + (_esc(q["answer"]) if q.get("answer") is not None else "") for q in g["questions"])
    if kind == "needs_more_info":
        return _esc(v.get("next_step")) or "Waits for another run"
    if kind == "env_bug":
        owner = _esc(str(v.get("owner_role") or "").replace("_", " "))
        return f"To be fixed by {owner}" if owner else "To be fixed in the test bench"
    return "—" if kind else "The failure analyst has not looked at it yet"


def _table(gs, bug_text):
    order = list(VERDICTS)
    rows = ""
    for g in sorted(gs, key=lambda g: order.index(g["kind"]) if g["kind"] in order else 9):
        words, colour = VERDICTS.get(g["kind"], (g["kind"], "gray"))
        title = (g["verdict"] or {}).get("title") or (g["bug"] or {}).get("title")
        rows += (f"<tr><td><span class='id'>{_esc(g['id'])}</span></td><td class='wide'>"
                 + (f"{_esc(title)}<br>" if title else "")
                 + f"<code style='overflow-wrap:anywhere'>{_esc(g['failure'].get('first_error'))}</code></td>"
                 f"<td>{chip(words, colour)}</td><td class='num'>{len(g['runs'])}</td>"
                 f"<td class='wide'>{_meaning(g, bug_text)}</td></tr>")
    return ("<div class='tw' style='max-height:none'><table><thead><tr><th>Group</th><th>Failure</th><th>Verdict</th>"
            f"<th class='num'>Runs</th><th>Meaning</th></tr></thead><tbody>{rows}</tbody></table></div>")


def groups_section(current, earlier, bug_text):
    if not current and not earlier:
        return ""
    out = f"<h2 class='sec' id='groups'>Failure groups <span class='count'>{len(current)}</span></h2>"
    if current:
        parts = [(sum(1 for g in current if g["kind"] == k), words) for k, (words, _c) in VERDICTS.items()]
        out += ("<p class='muted'>Failures with the same first error, from the last debug run: "
                + " · ".join(f"{n} {words[0].lower() + words[1:] if words != 'RTL bug' else words}"
                             for n, words in parts if n) + ".</p>" + _table(current, bug_text))
    else:
        out += "<div class='card'><div class='empty'><b>The last debug run had no failures</b></div></div>"
    if earlier:
        out += (f"<details><summary>Not seen in the last debug run ({len(earlier)})</summary>"
                + _table(earlier, bug_text) + "</details>")
    return out


def decisions(state, gs):
    """[(question, groups that wait for it)]: waiting first, then the team's answers, then decided."""
    out = {}
    for g in gs:
        for q in g["questions"]:
            out.setdefault(q["id"], (q, []))[1].append(g)
    for q in state.d.get("questions", []):
        if q["from_role"] in ("failure_analyst", "failure_reviewer"):
            out.setdefault(q["id"], (q, []))
    order = {"waiting": 0, "team": 1, "decided": 2}
    return sorted(out.values(), key=lambda x: order[_state_of(x[0])])


def decisions_section(state, gs, cards):
    """`cards`: how to draw a question in each state (the Questions page's own cards)."""
    items = decisions(state, gs)
    if not items:
        return ""
    shown = done = ""
    n = 0
    for q, waiting in items:
        what = "".join(
            f"<div style='margin:4px 0'><span class='id'>{_esc(g['id'])}</span> {_esc(g['verdict'].get('title'))} "
            f"<span class='muted'>· {len(g['runs'])} failing run(s)</span><dl class='kv'>"
            f"<dt>The test bench expected</dt><dd>{_esc(g['verdict'].get('expected')) or '—'}</dd>"
            f"<dt>The design did</dt><dd>{_esc(g['verdict'].get('observed')) or '—'}</dd></dl></div>" for g in waiting)
        kind = _state_of(q)
        block = f"<div id='dec-{_esc(q['id'])}'>{cards[kind](q)}"
        if what:
            block += (f"<details{' open' if kind != 'decided' else ''} style='margin:-8px 0 20px'><summary>Failures "
                      f"that depend on {_esc(q['id'])}</summary>{what}</details>")
        block += "</div>"
        if kind == "decided":
            done += block
        else:
            shown += block
            n += 1
    return (f"<h2 class='sec' id='decisions'>Spec decisions <span class='count'>{n}</span></h2>"
            "<p class='muted'>The spec allows more than one behaviour here, so the team cannot say who is wrong. "
            "If your answer is not what the design did, the failure is an RTL bug; if it is, the test bench "
            "must change.</p>"
            + (shown or "<div class='card'><div class='empty'><b>Nothing left to decide</b></div></div>")
            + (f"<details><summary>Decided ({len(items) - n})</summary>{done}</details>" if done else ""))
