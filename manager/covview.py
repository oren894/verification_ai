"""The Coverage page: how much is covered, and exactly which cases are not.

Everything comes from the newest genuine imc report (imc_report.latest_report), so the page is
right as soon as `vai_sim.py coverage` made one; the last debug / closure numbers are used only
when that report cannot be read. No agent computes anything here.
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
    ("partial", "Partly covered", "Most of the rule was exercised; the cases listed here were not."),
]
_PRIO = {"high": 0, "medium": 1, "low": 2}
MAX_CASES = 40

CSS = """<style>
.cv{overflow-wrap:anywhere}
.cv-hero{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:16px;margin-bottom:16px}
.cv-hero .card{margin:0;padding:24px 28px}
.cv-hero .k{font-weight:650;color:var(--ink2)}
.cv-hero .big{font-size:60px;line-height:1.1;font-weight:750;letter-spacing:-.035em;font-variant-numeric:tabular-nums;margin:6px 0 14px}
.cv-hero .big.s{font-size:40px;line-height:1.65}
.cv-hero .big small{font-size:18px;font-weight:600;color:#56657a;letter-spacing:0;margin-left:8px}
.cv-hero .bar{height:12px;margin:0 0 12px;overflow:visible}
.cv-hero p{margin:0;color:#56657a}.cv-hero p b{color:#b45309}.cv-hero p b.ok{color:#047857}
.cv-tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(132px,1fr));gap:10px;margin:0 0 8px}
.cv-tile{background:#fff;border:1px solid var(--line);border-radius:12px;padding:10px 14px}
.cv-tile div:first-child{display:flex;justify-content:space-between;align-items:baseline}
.cv-tile span{font-size:14px;color:#56657a;font-variant-numeric:tabular-nums}
.cv-tile.open{border-color:#fcd34d;background:#fffdf5}.cv-tile.open span{color:#b45309;font-weight:650}
.cv-tile .bar{height:5px}.cv-tile.open .bar b{background:#f59e0b}
.cv-rows{padding:0;overflow:hidden}
.cv-row{display:grid;grid-template-columns:92px minmax(0,1fr) 150px;gap:18px;padding:18px 22px;border-top:1px solid #eef2f7}
.cv-row:first-child{border-top:0}
.cv-row .rule{color:var(--ink);line-height:1.5}
.cv-row .prio{font-size:13.5px;color:#56657a;margin-top:6px}
.cv-row .m{text-align:right;font-variant-numeric:tabular-nums}.cv-row .m b{font-size:19px}
.cv-row .m div:nth-child(2){font-size:14px;color:#56657a}.cv-row .bar{height:6px;margin-top:6px}
.cv-row .bar b{background:#f59e0b}.cv .bar.zero{background:#fecaca}
.cv-miss{list-style:none;margin:10px 0 0;padding:0}
.cv-miss li{position:relative;padding:4px 0 4px 24px;font-weight:600;color:#92400e}
.cv-miss li:before{content:"";position:absolute;left:3px;top:12px;width:9px;height:9px;border-radius:50%;border:2px solid #f59e0b}
.cv-miss code{font-weight:400;margin-left:6px;color:#56657a;background:none;border:0;padding:0}
.cv-miss span{display:block;font-weight:400;color:#56657a}
.cv .why{color:#56657a;margin-top:6px}
@media (max-width:760px){.cv-hero{grid-template-columns:1fr}.cv-row{grid-template-columns:1fr;gap:8px}.cv-row .m{text-align:left}
 .cv-hero .big{font-size:46px}}
</style>"""


def pct(value):
    """Rounded down, so 99.999 never reads as 100."""
    return "—" if value is None else f"{math.floor(value * 100 + 1e-6) / 100:g}%"


def _esc(text):
    return html.escape(str(text or ""))


def _bar(value, goal=None):
    mark = f"<em style='left:{min(100, goal)}%' title='goal'></em>" if goal is not None and goal < 100 else ""
    return (f"<div class='bar{'' if value else ' zero'}'><b style='width:{max(0, min(100, value or 0))}%'></b>"
            f"{mark}</div>")


def live(project):
    """What the newest genuine report says: {"overall", "cov", "missing", "report", "call"}.

    "cov" (status per rule) is None with "why" when the report cannot be matched to the rules.
    None when there is no report."""
    path, call = imc_report.latest_report(project)
    if path is None:
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        entries = imc_report.parse(f.read())
    source = imc_report.source_items(project)
    top = entries
    summary = call["reports"].get("summary")
    if summary and summary["path"] != path and os.path.exists(summary["path"]) \
            and imc_report.sha256(summary["path"]) == summary["sha256"]:
        with open(summary["path"], encoding="utf-8", errors="replace") as f:
            top = imc_report.parse(f.read()) or entries
    whole = imc_report.overall(top, source)
    al_ids = [a for a, r in sitefacts.parse_al(project.al_file()).items()
              if not r["removed"] and not r.get("assumption")]
    tags = imc_report.tag_map(project)
    res, why = imc_report.evaluate(project, al_ids)
    if res is not None and not (al_ids and tags):
        res, why = None, "no coverage code carries the rules' IDs yet" if al_ids else "the attribute list is empty"
    cov = None
    if res is not None:
        cov = {"ran": True, "percent": whole["percent"] if whole else None, "iteration": None, "from": None,
               "per_id": {c["al_id"]: c for c in res["al_coverage"]}, "holes": {}, "disagree": [],
               "source": path}
    return {"overall": whole, "cov": cov, "why": why, "tags": tags, "report": path, "call": call,
            "missing": imc_report.missing_cases(entries, source)}


def percent(project, state):
    """The functional coverage to show anywhere: the newest report's, else the last one recorded."""
    now = live(project)
    if now and now["overall"]:
        return now["overall"]["percent"]
    last = state.d["stages"].get("closure", {}).get("coverage")
    return last if last is not None else (state.d.get("coverage_check") or {}).get("percent")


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


def body(project, state):
    """The page's content under its header."""
    warn = problem_card(project, state)
    now = live(project)
    facts = sitefacts.collect(project, state, cov=now["cov"] if now else None)
    if not now and not facts["coverage"]["ran"]:
        return CSS + (warn or "<div class='card'><div class='empty'><b>No coverage run yet</b>The percentage and what "
                      "is not covered appear here after the first coverage run.</div></div>")
    goal = facts["coverage"]["goal_percent"]
    active = [a for a in facts["attributes"] if not a["removed"] and not a.get("assumption")]
    waived = [a for a in active if a["checked"] == "waived"]
    rules = [a for a in active if a["checked"] != "waived"] if facts["coverage"]["ran"] else []
    missing = dict(now["missing"]) if now else {}

    out = CSS + "<div class='cv'>" + warn + _hero(percent(project, state), goal, now, rules, missing)
    if now and now["cov"] is None:
        out += (f"<div class='card warn'><b>Not matched to the rules:</b> {_esc(now['why'])}. The percentage and the "
                "missing cases below are still from the report.</div>")
    if rules:
        out += _tiles(rules)
    holes = _holes(state) if not (now and now["cov"]) else {}
    out += _rules(rules, now["tags"] if now else {}, missing, holes)
    out += _untied(missing) + _covered(rules, waived) + _source(project, now, facts)
    return out + "</div>"


def _hero(value, goal, now, rules, missing):
    whole = now["overall"] if now else None
    line = ""
    if whole:
        left = whole["total"] - whole["covered"]
        line = (f"{whole['covered']:,} of {whole['total']:,} planned cases happened in the tests. "
                + (f"<b>{left:,} still missing.</b>" if left else "<b class='ok'>Nothing is missing.</b>"))
    out = (f"<div class='cv-hero'><div class='card'><div class='k'>Functional coverage</div>"
           f"<div class='big'>{pct(value)}<small>goal {goal}%</small></div>{_bar(value, goal)}<p>{line}</p></div>")
    if rules:
        hit = sum(1 for a in rules if a["checked"] == "hit")
        left = len(rules) - hit
        out += (f"<div class='card'><div class='k'>Rules fully covered</div>"
                f"<div class='big s'>{hit}<small>of {len(rules)}</small></div>{_bar(100.0 * hit / len(rules))}<p>"
                + (f"<b>{left} not fully covered.</b>" if left else "<b class='ok'>Every rule is covered.</b>")
                + "</p></div>")
    return out + "</div>"


def _tiles(rules):
    groups = {}
    for a in rules:
        groups.setdefault(a["group"], []).append(a)
    out = ""
    for name, members in groups.items():
        hit = sum(1 for a in members if a["checked"] == "hit")
        out += (f"<div class='cv-tile{'' if hit == len(members) else ' open'}'><div><b>{_esc(name)}</b>"
                f"<span>{hit} of {len(members)}</span></div>{_bar(100.0 * hit / len(members))}</div>")
    return f"<h2 class='sec'>Rules covered, by group</h2><div class='cv-tiles'>{out}</div>"


def rule_status(project, state):
    """For the AL page: {AL ID: {"implemented", "checked", "percent", "missing" (in words)}} from the
    newest report; {} before there is one."""
    now = live(project)
    if not now or now["cov"] is None:
        return {}
    out = {}
    for a in sitefacts.collect(project, state, cov=now["cov"])["attributes"]:
        if a["removed"] or a.get("assumption"):
            continue
        cases = [] if a["checked"] == "hit" else [
            c for p in _places(a["id"], now["tags"], now["missing"]) for c in now["missing"][p]]
        out[a["id"]] = {"implemented": a["implemented"], "checked": a["checked"],
                        "percent": pct(a["coverage_percent"]), "missing": [_words(c["name"]) for c in cases]}
    return out


def al_banner(project, state, rules):
    """The strip above the attribute list: the percentage, the rules, "show only what is missing"."""
    if not rules:
        return ""
    value = percent(project, state)
    left = sum(1 for r in rules.values() if r["checked"] not in ("hit", "waived"))
    return (f"<div class='alcov'><b class='p'>{pct(value)}</b>{_bar(value)}<label><input type='checkbox' "
            "onchange=\"document.querySelector('.sheet.al').classList.toggle('only',this.checked)\">"
            f"Show only the {left} not fully covered</label><div class='t'>Checked below comes from "
            "the newest coverage report, Implemented from the test bench code. <a href='/coverage'>See the Coverage page</a></div></div>")


def _places(aid, tags, missing):
    """The items with missing cases that carry this rule's tag."""
    return list(dict.fromkeys(p for t in tags.get(aid, []) for p in missing
                              if p[0] == t["group"] and t["item"] in (None, p[1])))


def _words(name):
    words = name.split("::")[-1].split(".")[-1]
    for prefix in ("b_", "bin_"):
        if words.startswith(prefix):
            words = words[len(prefix):]
    words = words.replace("_", " ").strip()
    return words[:1].upper() + words[1:]


def _case(c):
    """One missing case, in words, with its name in the code."""
    e = c["entry"]
    part = f" · {e['covered']} of {e['total']}" if e["covered"] else ""
    note = f"<span>{_esc(c['note'])}</span>" if c["note"] else ""
    return f"<li>{_esc(_words(c['name']))}{part} <code>{_esc(c['name'])}</code>{note}</li>"


def _cases(cases):
    more = f"<li>and {len(cases) - MAX_CASES} more</li>" if len(cases) > MAX_CASES else ""
    return f"<ul class='cv-miss'>{''.join(_case(c) for c in cases[:MAX_CASES])}{more}</ul>" if cases else ""


def _meter(value, covered=None, total=None):
    return (f"<div class='m'><b>{pct(value)}</b><div>{f'{covered} of {total} cases' if total else ''}</div>"
            f"{_bar(value) if value is not None else ''}</div>")


def _holes(state):
    out = {}
    for h in state.d["stages"].get("closure", {}).get("holes", []):
        out.setdefault(h["al_id"], []).append(h)
    return out


def _rules(rules, tags, missing, holes):
    """The rules that are not fully covered, with their missing cases (taken out of `missing`)."""
    left = [a for a in rules if a["checked"] != "hit"]
    if not rules:
        return ""
    out = f"<h2 class='sec' id='missing'>What is not covered <span class='count'>{len(left)}</span></h2>"
    if not left:
        return out + "<div class='card'><div class='empty'><b>Every rule is fully covered</b></div></div>"
    places = {a["id"]: _places(a["id"], tags, missing) for a in left}
    for key, title, meaning in NOT_COVERED:
        members = sorted((a for a in left if a["checked"] == key),
                         key=lambda a: (_PRIO.get(a["priority"].strip("` *").lower(), 3), a["id"]))
        if not members:
            continue
        rows = "".join(_rule_row(a, [c for p in places[a["id"]] for c in missing[p]],
                                 holes.get(a["id"], [])) for a in members)
        out += (f"<div class='card-h' style='margin:18px 0 8px'><div><b>{title}</b> "
                f"<span class='muted'>{meaning}</span></div>{chip(len(members), 'amber' if key == 'partial' else 'red')}"
                f"</div><div class='card cv-rows'>{rows}</div>")
    for p in {p for ps in places.values() for p in ps}:
        missing.pop(p, None)
    extra = [h for aid, hs in holes.items() if aid not in places for h in hs]
    if extra:
        out += ("<div class='card'><h3>Other holes from the last run</h3><ul>"
                + "".join(f"<li><span class='id'>{_esc(h['al_id'])}</span> {_esc(h.get('coverpoint'))}: "
                          f"{_esc(h.get('detail'))}</li>" for h in extra) + "</ul></div>")
    return out


def _rule_row(a, cases, holes):
    what = _cases(cases)
    if not cases:
        why = "" if a["checked"] == "no coverage" else a.get("coverage_detail")
        what = f"<div class='why'>{_esc(why)}</div>" if why else ""
        what += "".join(f"<div class='why'>{_esc(h.get('coverpoint'))}: {_esc(h.get('detail'))}</div>" for h in holes)
        planned = [c["case"] for c in a["coverage_rows"] if c["case"]]
        if planned:
            what += (f"<details><summary>{len(planned)} planned case{'s' if len(planned) > 1 else ''}</summary><ul>"
                     + "".join(f"<li>{_esc(c)}</li>" for c in planned) + "</ul></details>")
    counts = [(int(c), int(t)) for c, t in imc_report.FRAC_RE.findall(a.get("coverage_detail") or "")]
    covered, total = sum(c for c, _ in counts), sum(t for _, t in counts)
    prio = f"<div class='prio'>{_esc(a['priority'])} priority</div>" if a["priority"].strip("—- ") else ""
    return (f"<div class='cv-row'><div><a class='id' href='/doc?name=al#al-{_esc(a['id'])}' title='Show it in the "
            f"attribute list'>{_esc(a['id'])}</a>{prio}</div>"
            f"<div><div class='rule'>{_esc(a['attribute'])}</div>{what}</div>"
            f"{_meter(a['coverage_percent'], covered, total)}</div>")


def _untied(missing):
    """Missing cases on coverpoints that no open rule claims: shown, not dropped."""
    if not missing:
        return ""
    rows = "".join(f"<div class='cv-row'><div></div><div><div class='rule'><code>{_esc(g)}.{_esc(i)}</code></div>"
                   f"{_cases(cases)}</div><div></div></div>" for (g, i), cases in missing.items())
    return (f"<h2 class='sec'>Missing cases with no rule <span class='count'>{sum(map(len, missing.values()))}</span></h2>"
            f"<div class='card cv-rows'>{rows}</div>")


def _covered(rules, waived):
    out = ""
    for title, members in (("Fully covered rules", [a for a in rules if a["checked"] == "hit"]),
                           ("Waived rules", waived)):
        if members:
            out += (f"<details><summary>{title} ({len(members)})</summary><div class='tw'><table><tbody>"
                    + "".join(f"<tr><td style='white-space:nowrap'><span class='id'>{_esc(a['id'])}</span></td>"
                              f"<td>{_esc(a['attribute'])}</td></tr>" for a in members)
                    + "</tbody></table></div></details>")
    return out


def _source(project, now, facts):
    if not now:
        return f"<p class='muted small'>From: {_esc(facts['coverage']['source'])}</p>"
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(now["call"].get("start", 0)))
    out = (f"<p class='muted small'>From the coverage report of {when}, "
           f"<code>{_esc(os.path.relpath(now['report'], project.root))}</code></p>")
    for c in now["call"]["reports"].get("configs", []):
        out += (f"<p class='muted small'>Configuration <code>{_esc(c['config'])}</code> ({c['runs']} runs) is a "
                f"different model and is reported apart: <code>{_esc(os.path.relpath(c['path'], project.root))}</code></p>")
    return out
