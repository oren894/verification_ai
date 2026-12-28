"""Facts for the project site, collected by the manager, not by an agent.

The site author writes the pages; what the pages claim about status comes from
here, so it is the same every time and cannot be invented:

- every AL ID, its group, attribute text, priority and its own
  Implemented / Checked cells, read from the AL tables;
- where each AL ID is implemented: every `AL: GRP-NN` tag found in sv/,
  sorted by kind (coverage, assertion, scoreboard/model, stimulus, test ...);
- whether it is checked: the per-ID result of the last coverage run
  (debug_runner's `al_coverage`), else its hole list, else nothing;
- the VP traceability rows that name each ID;
- stage progress, spec files, questions.

Written to `.vai/site/facts.json`; spec markdown is pre-rendered to
`.vai/site/spec/<name>.html` (with heading anchors) for the agent to use.
Python 3.9, standard library only.
"""

import datetime
import json
import os
import re
import shutil

ID_RE = re.compile(r"\b([A-Z]{3}-\d{2,3})\b")
TAG_RE = re.compile(r"AL\s*:\s*([A-Z]{3}-\d{2,3}(?:\s*[,/ ]\s*[A-Z]{3}-\d{2,3})*)")
SV_EXT = (".sv", ".svh", ".v", ".sva", ".f")

# Where a tag sits says what kind of evidence it is. First match wins.
KIND_BY_PATH = [
    ("coverage", ("components/coverage/", "items/coverage_item/")),
    ("assertion", ("sva/",)),
    ("checker", ("components/scoreboard/", "components/reference_model/", "items/output_item/")),
    ("test", ("tests/",)),
    ("stimulus", ("sequences/", "items/input_item/", "generation_parameters/")),
    ("agent", ("agents/",)),
]


def _kind(rel):
    for kind, parts in KIND_BY_PATH:
        if any(p in rel for p in parts):
            return kind
    return "environment"


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _is_rule(cells):
    return all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c)


def parse_tables(md):
    """Yield (heading, header_cells, row_cells) for every markdown table row."""
    heading, header, prev_table = "", None, False
    for line in md.splitlines():
        if re.match(r"#{1,6} ", line):
            heading = line.lstrip("#").strip()
        if line.lstrip().startswith("|"):
            cells = _cells(line)
            if not prev_table:
                header = cells
            elif not _is_rule(cells):
                yield heading, header, cells
            prev_table = True
        else:
            prev_table = False


def _col(header, *names):
    low = [h.lower() for h in header]
    for n in names:
        for i, h in enumerate(low):
            if h.startswith(n):
                return i
    return None


def parse_al(path):
    """AL rows keyed by ID, in file order.

    The team format: one attribute row (ID filled), then one row per coverage case with the ID
    cell empty (Coverage and Coverage Priority filled). Older ALs with a single "Test cases"
    cell and one "Priority" column still parse."""
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", errors="replace") as f:
        md = f.read()
    last = None
    for heading, header, row in parse_tables(md):
        i_id = _col(header, "id")
        if i_id is None or i_id >= len(row):
            continue

        def get(*names):
            i = _col(header, *names)
            return row[i].strip() if i is not None and i < len(row) else ""

        cov = get("coverage (", "coverage\u00a0(", "test case") or (
            get("coverage") if _col(header, "coverage priority") != _col(header, "coverage") else "")
        cell = row[i_id].strip("` *")
        m = ID_RE.fullmatch(cell)
        if not m:
            if not cell and last is not None and last["section"] == heading and cov:
                last["coverage_rows"].append({"case": cov, "priority": get("coverage priority")})
            continue
        aid = m.group(1)
        last = out[aid] = {
            "id": aid,
            "group": aid.split("-")[0],
            "section": heading,
            "attribute": get("attribute (", "attribute"),
            "notes": get("notes"),
            "spec_ref": get("spec ref", "spec"),
            "test_cases": cov,
            "priority": get("attribute priority", "priority"),
            "coverage_rows": ([{"case": cov, "priority": get("coverage priority")}] if cov else []),
            "al_implemented": get("implemented"),
            "al_checked": get("checked"),
            "removed": get("attribute (", "attribute").lower().startswith("removed"),
        }
        # System assumptions (SYS group): no priority, status or coverage of their own.
        last["assumption"] = aid.startswith("SYS-") or last["attribute"].lower().startswith("assumption")
    return out


def scan_tags(root):
    """AL ID -> list of {file, line, kind, text} from `AL: ...` tags in sv/."""
    found = {}
    sv = os.path.join(root, "sv")
    if not os.path.isdir(sv):
        return found
    for dirpath, _dirs, files in os.walk(sv):
        for name in sorted(files):
            if not name.endswith(SV_EXT):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            try:
                with open(full, encoding="utf-8", errors="replace") as f:
                    lines = f.readlines()
            except OSError:
                continue
            for n, line in enumerate(lines, 1):
                for m in TAG_RE.finditer(line):
                    for aid in ID_RE.findall(m.group(1)):
                        found.setdefault(aid, []).append({
                            "file": rel, "line": n, "kind": _kind(rel),
                            "text": line.strip()[:200]})
    return found


def vp_rows(path):
    """AL ID -> VP table rows (heading + cells) that mention it."""
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", errors="replace") as f:
        md = f.read()
    for heading, header, row in parse_tables(md):
        for aid in set(ID_RE.findall(" ".join(row))):
            out.setdefault(aid, []).append({
                "section": heading, "columns": header, "cells": row})
    return out


def _coverage(state):
    """The latest per-ID coverage result the debug runner reported."""
    st = state.d["stages"].get("closure", {})
    return {
        "ran": st.get("coverage") is not None or bool(st.get("al_coverage")),
        "percent": st.get("coverage"),
        "iteration": st.get("iteration"),
        "from": st.get("coverage_from"),
        "per_id": {c["al_id"]: c for c in st.get("al_coverage", [])},
        "source": st.get("al_coverage_source"),
        "disagree": st.get("al_coverage_disagree", []),
        "holes": {h["al_id"]: h for h in st.get("holes", [])},
    }


def status_for(aid, tags, cov, waived=False):
    kinds = sorted({t["kind"] for t in tags})
    implemented = "yes" if tags else "no"
    if "coverage" not in kinds and tags:
        implemented = "partial"  # checked by code, but no coverpoint names it
    if waived and not (aid in cov["per_id"] and cov["per_id"][aid]["status"] == "hit"):
        checked = "waived"
    elif not cov["ran"]:
        checked = "not run"
    elif aid in cov["per_id"]:
        checked = cov["per_id"][aid]["status"]
    elif aid in cov["holes"]:
        checked = "missed"
    elif "coverage" in kinds:
        checked = "hit"  # covered, run, and not listed as a hole
    else:
        checked = "no coverage"
    return implemented, checked, kinds


def collect(project, state, cov=None):
    """`cov`: coverage facts to use instead of the ones in the state (same shape as _coverage)."""
    import pipeline  # late: pipeline imports runner, which imports nothing from here

    al = parse_al(project.al_file())
    tags = scan_tags(project.root)
    vp = vp_rows(project.vp_file())
    cov = cov or _coverage(state)

    attributes = []
    for aid, row in al.items():
        t = tags.get(aid, [])
        waived = any("waived" in " ".join(r["cells"]).lower() for r in vp.get(aid, []))
        implemented, checked, kinds = status_for(aid, t, cov, waived)
        if row.get("assumption"):
            implemented = checked = "assumption"
        c = cov["per_id"].get(aid) or cov["holes"].get(aid) or {}
        bug_ids = [b["id"] for b in state.d.get("bugs", [])
                   if aid in (b.get("al_ids") or []) and b["status"] in ("suspected", "confirmed", "retest")]
        attributes.append(dict(row, implemented=implemented, checked=checked, open_bugs=bug_ids,
                               evidence_kinds=kinds, evidence=t,
                               coverage_percent=c.get("percent"),
                               coverage_detail=c.get("detail", ""),
                               vp_rows=vp.get(aid, [])))
    unknown_tags = sorted(set(tags) - set(al))

    totals = {"attributes": len(attributes),
              "active": sum(1 for a in attributes if not a["removed"] and not a.get("assumption"))}
    for key in ("implemented", "checked"):
        counts = {}
        for a in attributes:
            if not a["removed"] and not a.get("assumption"):
                counts[a[key]] = counts.get(a[key], 0) + 1
        totals[key] = counts

    stages = []
    for sid in pipeline.STAGE_IDS:
        st = state.d["stages"].get(sid, {"status": "pending"})
        stages.append({"id": sid, "status": st["status"], "round": st.get("round"),
                       "iteration": st.get("iteration"),
                       "gate": state.d["gates"].get(sid)})

    return {
        "generated": datetime.datetime.now().isoformat(timespec="seconds"),
        "project": {"name": project.cfg.get("project_name"), "block": project.block,
                    "author": project.cfg.get("author"), "company": project.cfg.get("company"),
                    "root": project.root},
        "documents": {
            "verification_spec": _exists(project.derived_spec_file()),
            "specs": project.specs(),
            "al": project.al_file() if os.path.exists(project.al_file()) else None,
            "vp": project.vp_file() if os.path.exists(project.vp_file()) else None,
            "spec_questions": _exists(project.path("docs", "spec_questions.md")),
            "spec_answers": _exists(project.path("docs", "spec_answers.md")),
            "decisions": _exists(project.path("docs", "decisions.md")),
            "reports": sorted(_rel(project, p) for p in _glob(project.path("reports"), ".md")),
        },
        "stages": stages,
        "coverage": {"ran": cov["ran"], "percent": cov["percent"], "iteration": cov["iteration"],
                     "from": cov["from"],
                     "source": cov["source"], "agent_disagreed_on": cov["disagree"],
                     "goal_percent": project.rule("loops").get("coverage_goal_percent")},
        "totals": totals,
        "attributes": attributes,
        "tags_without_al_id": {aid: tags[aid] for aid in unknown_tags},
        "agents": _agents(project, state),
        "messages": state.d.get("events", [])[-200:],
        "questions": [{k: q.get(k) for k in ("id", "question", "spec_ref", "assumption",
                                             "blocking", "answer", "from_role", "category",
                                             "severity", "issue", "why", "options", "recommended")}
                      for q in state.d["questions"]],
        "bugs": [{k: b.get(k) for k in ("id", "title", "status", "al_ids", "spec_ref", "expected",
                                         "observed", "first_error", "runs", "repro", "report", "found")}
                 for b in state.d.get("bugs", [])],
        "status_legend": {
            "bug": {"suspected": "RTL bug claim upheld by the reviewer, waiting for the engineer",
                    "confirmed": "the engineer confirmed it; with the designer",
                    "retest": "the designer fixed it; retest pending",
                    "closed": "retest passed", "rejected": "the engineer said it is not an RTL bug"},
            "implemented": {"yes": "a coverpoint and other code name the ID",
                            "partial": "code names the ID, but no coverpoint does",
                            "no": "no `AL:` tag in sv/ names the ID",
                            "assumption": "a system assumption (SYS): nothing to implement or check"},
            "checked": {"hit": "covered and hit in the last coverage run",
                        "partial": "some bins hit", "missed": "coverage exists, not hit",
                        "not in report": "tagged, but the item is missing from the imc report",
                        "no coverage": "coverage run, but nothing covers the ID",
                        "not run": "no coverage run yet",
                        "waived": "waived by a human decision"},
        },
    }


def _agents(project, state):
    import agents_view
    return {"active": state.d.get("active"), "status": agents_view.summary_json(project, state),
            "page": "agents.html"}


def _exists(p):
    return p if os.path.exists(p) else None


def _glob(d, ext):
    if not os.path.isdir(d):
        return []
    return [os.path.join(d, n) for n in os.listdir(d) if n.endswith(ext)]


def _rel(project, p):
    return os.path.relpath(p, project.root).replace(os.sep, "/")


def prepare(project, state):
    """Write facts.json and the pre-rendered spec; return the facts."""
    import web

    out = project.vai_dir("site")
    facts = collect(project, state)
    spec_dir = os.path.join(out, "spec")
    if os.path.isdir(spec_dir):
        shutil.rmtree(spec_dir)
    os.makedirs(spec_dir)
    rendered = []
    sources = project.specs()
    if os.path.exists(project.derived_spec_file()):
        sources = [project.derived_spec_file()] + sources
    for s in sources:
        name = os.path.basename(s)
        if s.endswith((".md", ".markdown", ".txt")):
            with open(s, encoding="utf-8", errors="replace") as f:
                html_text = web.markdown(f.read(), anchors=True)
            dest = os.path.join(spec_dir, os.path.splitext(name)[0] + ".html")
            with open(dest, "w", encoding="utf-8") as f:
                f.write(html_text)
            rendered.append({"spec": s, "html_fragment": dest,
                             "role": "verification spec (ours, binding)"
                             if s == project.derived_spec_file() else "source document"})
        else:
            rendered.append({"spec": s, "html_fragment": None})
    facts["spec_rendered"] = rendered
    with open(os.path.join(out, "facts.json"), "w", encoding="utf-8") as f:
        json.dump(facts, f, indent=2)
    return facts


def check_site(project, facts):
    """What the published site is missing: problems the manager reports back."""
    site = project.path("site")
    problems = []
    if not os.path.exists(os.path.join(site, "index.html")):
        problems.append("site/index.html is missing")
    text = ""
    for dirpath, _d, files in os.walk(site) if os.path.isdir(site) else []:
        for n in files:
            if n.endswith((".html", ".js", ".json")):
                with open(os.path.join(dirpath, n), encoding="utf-8", errors="replace") as f:
                    content = f.read()
                text += content
                if re.search(r"""(src|href)\s*=\s*["']https?://""", content) \
                        or re.search(r"""@import\s+url\(\s*["']?https?://""", content):
                    problems.append(f"{n} loads a remote resource (the site must work offline)")
                if n.endswith(".html") and n != "agents.html" and "vai-theme.css" not in content:
                    problems.append(f"{n} does not link data/vai-theme.css (the shared design)")
    missing = [a["id"] for a in facts["attributes"] if a["id"] not in text]
    if missing:
        problems.append("AL IDs not shown anywhere on the site: " + ", ".join(missing))
    return sorted(set(problems))


FACTS_JS = "site/data/facts.js"
THEME_CSS_FILE = "site/data/vai-theme.css"


def write_facts_js(project, facts=None, state=None):
    """site/data/facts.js: `window.VAI_FACTS = {...}`; works from file:// (no fetch)."""
    if facts is None:
        facts = collect(project, state)
    path = project.path(*FACTS_JS.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = json.dumps(facts, indent=1).replace("</", "<\\/")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("// Written by the manager on every change. Do not edit.\n"
                f"window.VAI_FACTS = {data};\n")
    os.replace(tmp, path)
    write_theme_css(project)


def write_theme_css(project):
    """site/data/vai-theme.css: the dashboard's design system, so the site looks the same."""
    from theme import THEME_CSS
    path = project.path(*THEME_CSS_FILE.split("/"))
    text = "/* Written by the manager: the shared design of the dashboard and the site. Do not edit. */\n" + THEME_CSS
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return
    except OSError:
        pass
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
