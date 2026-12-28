"""The Coverage page: how much is covered, and what is not.

Nothing is computed by an agent here: the status per AL ID is sitefacts' (from the imc report the
manager parsed), the overall percentage and the holes are the last closure iteration's, and the
items below 100% are read from the newest genuine report (imc_report.latest_report).
Python 3.9, standard library only.
"""

import html
import math
import os
import time

import imc_report
import sitefacts
from theme import chip

# status -> (title, what it means), in the order shown: the worst first
NOT_COVERED = [
    ("missed", "Never happened", "It is measured, but no test has reached it yet."),
    ("no coverage", "Not measured", "No coverpoint in the test bench carries this rule's ID."),
    ("not in report", "Missing from the report", "The code measures it, but the coverage report does not list it: "
     "a wrong name, or the file was not compiled."),
    ("partial", "Partly covered", "Some of its cases happened, some did not."),
]
MAX_ITEMS = 300
_PRIO = {"high": 0, "medium": 1, "low": 2}

CSS = """<style>
.cv-bar{display:grid;grid-template-columns:120px minmax(0,1fr) 170px;gap:14px;align-items:center;padding:7px 0}
.cv-bar .bar{margin:0}.cv-bar .r{text-align:right;font-variant-numeric:tabular-nums}
.cv-bar .bar.zero{background:#fecaca}
.cv{overflow-wrap:anywhere}.cv ul{margin:4px 0 0;padding-left:20px}.cv td{overflow-wrap:anywhere}.cv .tw{max-height:none}
.cv td:first-child,.cv td.num{overflow-wrap:normal;white-space:nowrap}
@media (max-width:700px){.cv-bar{grid-template-columns:64px minmax(0,1fr) 120px}}
</style>"""


def pct(value):
    """Rounded down, so 99.999 never reads as 100."""
    return "—" if value is None else f"{math.floor(value * 100 + 1e-6) / 100:g}%"


def _esc(text):
    return html.escape(str(text or ""))


def _bar(value, goal=None):
    mark = f"<em style='left:{min(100, goal)}%'></em>" if goal is not None else ""
    return (f"<div class='bar{'' if value else ' zero'}'><b style='width:{max(0, min(100, value or 0))}%'></b>"
            f"{mark}</div>")


def _table(heads, rows):
    head = "".join(f"<th class='num'>{h[1:]}</th>" if h.startswith("#") else f"<th>{h}</th>" for h in heads)
    return f"<div class='tw'><table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"


def report_items(project):
    """(items below 100% as [(path, entry)], report path, reason when there is no report)."""
    path, why = imc_report.latest_report(project)
    if path is None:
        return [], None, why
    with open(path, encoding="utf-8", errors="replace") as f:
        entries = imc_report.parse(f.read())
    if not entries:
        return [], path, "no coverage lines recognised in the report"
    out = []
    for i, e in enumerate(entries):
        parent = i + 1 < len(entries) and entries[i + 1]["path"][:-1] == e["path"]
        if not parent and e["percent"] is not None and e["percent"] < 100:
            out.append((" › ".join(e["path"]), e))
    out.sort(key=lambda x: x[1]["percent"])
    return out, path, None


def _rule_row(a, holes):
    why = f"<div>{_esc(a['coverage_detail'])}</div>" if a.get("coverage_detail") else ""
    for h in holes:
        text = " — ".join(t for t in (h.get("coverpoint"), h.get("detail")) if t)
        if text and text != a.get("coverage_detail"):
            why += f"<div>{_esc(text)}</div>"
        if h.get("owner_role"):
            why += f"<div class='muted small'>To be closed by {_esc(h['owner_role'].replace('_', ' '))}</div>"
    cases = [c for c in a["coverage_rows"] if c["case"]]
    if cases:
        why += (f"<details><summary>{len(cases)} planned case(s)</summary><ul>"
                + "".join(f"<li>{_esc(c['case'])}</li>" for c in cases) + "</ul></details>")
    return (f"<tr><td><span class='id'>{_esc(a['id'])}</span></td><td class='wide'>{_esc(a['attribute'])}</td>"
            f"<td>{_esc(a['priority']) or '—'}</td><td class='num'>{pct(a['coverage_percent'])}</td>"
            f"<td class='wide'>{why or '—'}</td></tr>")


def _groups(rules):
    groups = {}
    for a in rules:
        groups.setdefault(a["group"], []).append(a)
    out = ""
    for name, members in groups.items():
        hit = sum(1 for a in members if a["checked"] == "hit")
        share = 100.0 * hit / len(members)
        out += (f"<div class='cv-bar'><b>{_esc(name)}</b>{_bar(share)}"
                f"<span class='r'>{hit} of {len(members)} · {pct(share)}</span></div>")
    return out


def body(project, state):
    """The page's content under its header."""
    facts = sitefacts.collect(project, state)
    cov = facts["coverage"]
    goal = cov["goal_percent"]
    items, report, why = report_items(project)
    warn = problem_card(project, state)
    if not cov["ran"] and report is None:
        return warn or ("<div class='card'><div class='empty'><b>No coverage run yet</b>The percentage and what is not "
                "covered appear here after the first coverage run (the last step, “Finish”).</div></div>")

    out = CSS + "<div class='cv'>" + warn
    if cov["ran"]:
        out += _rules_part(state, facts, cov, goal)
    else:
        check = state.d.get("coverage_check") or {}
        if check.get("percent") is not None:
            out += (f"<div class='card'><h3>Functional coverage: {pct(check['percent'])}</h3>"
                    f"{_bar(check['percent'], goal)}<p class='muted small'>From {_esc(check['where'])}. "
                    f"{_esc(check.get('note'))}</p></div>")
        else:
            out += ("<div class='card warn'><b>No percentage yet.</b> A coverage report exists, but no debug or "
                    "closure run has read it since; the next one sets the percentage and checks each rule.</div>")
    out += _items_part(project, items, report, why)
    return out + "</div>"


def problem(project, state):
    """(when, what) when the last coverage step gave no report, else None."""
    failed = imc_report.last_failure(project)
    if failed:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(failed[0])), failed[1]
    check = state.d.get("coverage_check") or {}
    if check.get("problem") and "failed" not in check["problem"]:
        return check["time"], f"{check['where']}: {check['problem']}"
    return None


def problem_card(project, state):
    p = problem(project, state)
    if not p:
        return ""
    return (f"<div class='card alert'><h3>The last coverage step gave no report</h3><p class='muted small'>{_esc(p[0])}"
            f" · any numbers on this page are older</p><pre style='white-space:pre-wrap'>{_esc(p[1])}</pre></div>")


def _rules_part(state, facts, cov, goal):
    active = [a for a in facts["attributes"] if not a["removed"] and not a.get("assumption")]
    waived = [a for a in active if a["checked"] == "waived"]
    rules = [a for a in active if a["checked"] != "waived"]
    hit = [a for a in rules if a["checked"] == "hit"]
    share = 100.0 * len(hit) / len(rules) if rules else None
    left = len(rules) - len(hit)
    holes = {}
    for h in state.d["stages"].get("closure", {}).get("holes", []):
        holes.setdefault(h["al_id"], []).append(h)

    out = (f"<div class='stats'><div class='stat'><div class='k'>Functional coverage</div>"
           f"<div class='v'>{pct(cov['percent'])}<small> / {goal}% goal</small></div>{_bar(cov['percent'], goal)}"
           f"<div class='s'>cases that happened in the tests</div></div>"
           f"<div class='stat'><div class='k'>Rules fully covered</div>"
           f"<div class='v'>{pct(share)}<small> {len(hit)} of {len(rules)}</small></div>{_bar(share)}</div>"
           f"<div class='stat{' alert' if left else ''}'><div class='k'>Rules not fully covered</div>"
           f"<div class='v'>{left}</div><div class='s'>"
           + (" · ".join(f"{n} {title.lower()}" for key, title, _ in NOT_COVERED
                         for n in [sum(1 for a in rules if a['checked'] == key)] if n) or "nothing left")
           + f"</div></div><div class='stat'><div class='k'>Coverage run</div>"
             f"<div class='v'>{_esc(cov['iteration']) or '—'}</div><div class='s'>"
           + _esc(cov.get("from") or "closure iteration")
           + (f" · {len(waived)} rule(s) waived" if waived else "") + "</div></div></div>")
    if rules:
        out += (f"<div class='card'><div class='card-h'><h3>Rules fully covered, by group</h3></div>"
                f"{_groups(rules)}</div>")

    out += f"<h2 class='sec'>Not covered <span class='count'>{left}</span></h2>"
    shown = set()
    for key, title, meaning in NOT_COVERED:
        members = [a for a in rules if a["checked"] == key]
        if not members:
            continue
        members.sort(key=lambda a: (_PRIO.get(a["priority"].strip("` *").lower(), 3), a["id"]))
        shown |= {a["id"] for a in members}
        out += (f"<div class='card'><div class='card-h'><h3>{title}</h3>{chip(len(members), _kind(key))}</div>"
                f"<p class='muted' style='margin:0'>{meaning}</p>"
                + _table(["ID", "Rule", "Priority", "#Covered", "What is missing"],
                         [_rule_row(a, holes.get(a["id"], [])) for a in members]) + "</div>")
    if rules and not left:
        out += "<div class='card'><div class='empty'><b>Every rule is fully covered</b></div></div>"
    elif not rules:
        out += "<div class='card'><div class='empty'><b>No rules to check</b>The attribute list is empty.</div></div>"

    # A hole on a rule the report calls covered, or on an unknown ID: shown, not dropped.
    extra = [h for aid, hs in holes.items() if aid not in shown for h in hs]
    if extra:
        out += ("<div class='card'><h3>Other holes from the last run</h3><p class='muted' style='margin:0'>The debug "
                "runner listed these, but the rule is waived, counted as covered, or not in the attribute list.</p>"
                + _table(["ID", "Coverpoint", "Detail"],
                         [f"<tr><td><span class='id'>{_esc(h['al_id'])}</span></td><td>{_esc(h.get('coverpoint'))}"
                          f"</td><td>{_esc(h.get('detail'))}</td></tr>" for h in extra]) + "</div>")
    for title, members in (("Fully covered rules", hit), ("Waived rules", waived)):
        if members:
            out += (f"<details><summary>{title} ({len(members)})</summary>"
                    + _table(["ID", "Rule", "#Covered"],
                             [f"<tr><td><span class='id'>{_esc(a['id'])}</span></td><td>{_esc(a['attribute'])}</td>"
                              f"<td class='num'>{pct(a['coverage_percent'])}</td></tr>" for a in members])
                    + "</details>")
    if cov["source"]:
        out += f"<p class='muted small'>Rule status from: {_esc(cov['source'])}</p>"
    return out


def _kind(key):
    return "amber" if key == "partial" else "red"


def _items_part(project, items, report, why):
    out = "<h2 class='sec'>Coverage items below 100%"
    out += f" <span class='count'>{len(items)}</span></h2>" if not why else "</h2>"
    if why:
        return out + f"<div class='card'><div class='empty'><b>Not available</b>{_esc(why)}</div></div>"
    out += (f"<p class='muted'>From the newest report, <code>{_esc(os.path.relpath(report, project.root))}</code>"
            + (f". The {MAX_ITEMS} least covered of {len(items)} are shown" if len(items) > MAX_ITEMS else "") + ".</p>")
    _path, call = imc_report.latest_report(project)
    for c in (call.get("reports", {}).get("configs", []) if isinstance(call, dict) else []):
        out += (f"<p class='muted'>Configuration <code>{_esc(c['config'])}</code> ({c['runs']} runs) is a different "
                f"model and is reported apart: <code>{_esc(os.path.relpath(c['path'], project.root))}</code></p>")
    if not items:
        return out + "<div class='card'><div class='empty'><b>Every item in the report is at 100%</b></div></div>"
    rows = [f"<tr><td style='white-space:normal' class='mono'>{_esc(name)}</td><td class='num'>{pct(e['percent'])}</td>"
            f"<td class='num'>{str(e['covered']) + ' of ' + str(e['total']) if e['total'] else '—'}</td></tr>"
            for name, e in items[:MAX_ITEMS]]
    return out + _table(["Item", "#Covered", "#Bins hit"], rows)
