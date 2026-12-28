"""Checked per AL ID, from the imc coverage report, by code, not by an agent.

1. `tag_map`: read the coverage sources (sv/components/coverage/) and find,
   for every `// AL: GRP-NN` tag, the covergroup and the coverpoint / cross
   (or the whole covergroup) it sits on.
2. `parse`: read imc's text report into entries (name, path, percent,
   covered/total). The parser is tolerant: it takes any line with a name and
   a percentage, and nests names by indentation, so it does not depend on one
   exact imc layout.
3. `per_id`: match each tagged item to its entry: status `hit` (100%),
   `partial`, `missed` (0%), `no coverage` (no tag), `not in report` (tag but
   the item is missing from the report: wrong name or not compiled).

Only a report that vai_sim.py produced is used: vai_sim writes its sha256 into
the journal (`.vai/sim_calls.jsonl`, which agents cannot write) and
`latest_report` refuses any file whose content does not match.
Python 3.9, standard library only.
"""

import hashlib
import json
import os
import re

ID_RE = re.compile(r"\b([A-Z]{3}-\d{2,3})\b")
TAG_RE = re.compile(r"AL\s*:\s*([A-Z]{3}-\d{2,3}(?:\s*[,/ ]\s*[A-Z]{3}-\d{2,3})*)")
CG_RE = re.compile(r"^\s*covergroup\s+(\w+)")
ITEM_RE = re.compile(r"^\s*(\w+)\s*:\s*(coverpoint|cross)\b")
END_RE = re.compile(r"^\s*endgroup\b")
PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
FRAC_RE = re.compile(r"\(?\s*(\d+)\s*/\s*(\d+)\s*\)?")
NAME_RE = re.compile(r"[A-Za-z_][\w$]*(?:(?:::|\.|/)[A-Za-z_][\w$]*|\[\d+\])*")
SKIP_WORDS = {"covergroup", "coverpoint", "cross", "instance", "type", "name", "total",
              "average", "overall", "metric", "goal", "status", "grade", "covered",
              "summary", "report", "uncovered", "weight", "bins", "bin", "score", "local",
              "cumulative", "self", "scope", "block", "expression", "toggle", "fsm", "assertion"}


# ---------------------------------------------------------------------------
# Tags in the coverage sources
# ---------------------------------------------------------------------------
def tag_map(project):
    """AL ID -> [{"group", "item", "file", "line"}]; item None = whole covergroup."""
    out = {}
    roots = [project.path("sv", "components", "coverage"), project.path("sv", "items", "coverage_item")]
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, _d, files in os.walk(root):
            for name in sorted(files):
                if name.endswith((".sv", ".svh")):
                    _scan(project, os.path.join(dirpath, name), out)
    return out


def _scan(project, path, out):
    rel = os.path.relpath(path, project.root).replace(os.sep, "/")
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    group, item = None, None
    for n, line in enumerate(lines, 1):
        code = line.split("//", 1)[0]
        m = CG_RE.match(code)
        if m:
            group, item = m.group(1), None
        m = ITEM_RE.match(code)
        if m and group:
            item = m.group(1)
        on_item = bool(ITEM_RE.match(code))
        on_group = bool(CG_RE.match(code))
        for t in TAG_RE.finditer(line):
            for aid in ID_RE.findall(t.group(1)):
                if group is None:
                    continue  # a tag outside any covergroup (e.g. a coverage map comment)
                target = item if on_item or (item and not on_group) else None
                if on_group:
                    target = None
                out.setdefault(aid, []).append({"group": group, "item": target,
                                                "file": rel, "line": n})
        if END_RE.match(code):
            group, item = None, None


BIN_RE = re.compile(r"(?<!\w)(?:wildcard\s+)?bins\s+(\w+)")


def source_items(project):
    """{covergroup: {coverpoint or cross: {bin: its comment}}} from the coverage sources."""
    out = {}
    for root in (project.path("sv", "components", "coverage"), project.path("sv", "items", "coverage_item")):
        for dirpath, _d, files in os.walk(root):
            for name in sorted(files):
                if not name.endswith((".sv", ".svh")):
                    continue
                with open(os.path.join(dirpath, name), encoding="utf-8", errors="replace") as f:
                    group = item = None
                    for line in f:
                        code, _, note = line.partition("//")
                        m = CG_RE.match(code)
                        if m:
                            group, item = out.setdefault(m.group(1), {}), None
                        m = ITEM_RE.match(code)
                        if m and group is not None:
                            item = group.setdefault(m.group(1), {})
                        if item is not None:
                            note = TAG_RE.sub("", note).strip(" \t\r\n-:;,.")
                            for b in BIN_RE.findall(code):
                                item[b] = note
                        if END_RE.match(code):
                            group = item = None
    return out


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------
def parse(text):
    """Entries: {"name", "path" (list of names), "percent", "covered", "total"}."""
    entries, stack = [], []  # stack of (indent, name)
    for raw in text.splitlines():
        if not raw.strip():
            continue
        line = raw.expandtabs(4)
        indent = len(line) - len(line.lstrip())
        pct = PCT_RE.search(line)
        frac = None
        for m in FRAC_RE.finditer(line):
            frac = m  # the last fraction on the line is the bin count
        if not pct and not frac:
            continue
        head = line[:pct.start()] if pct else line[:frac.start()]
        names = [m.group(0) for m in NAME_RE.finditer(head)
                 if m.group(0).lower() not in SKIP_WORDS]
        if not names:
            continue
        name = names[-1] if len(names) > 1 and names[0].lower() in SKIP_WORDS else names[0]
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path = [s[1] for s in stack] + [name]
        covered = total = None
        if frac:
            covered, total = int(frac.group(1)), int(frac.group(2))
        percent = float(pct.group(1)) if pct else (100.0 * covered / total if total else None)
        entries.append({"name": name, "path": path, "percent": percent,
                        "covered": covered, "total": total, "line": raw.strip()[:200]})
        stack.append((indent, name))
    return entries


def _segments(path):
    segs = []
    for p in path:
        segs += [s for s in re.split(r"::|\.|/", re.sub(r"\[\d+\]", "", p)) if s]
    return segs


def find(entries, group, item):
    """The report entries for one tagged item."""
    if item is None:
        hits = [e for e in entries if _segments([e["name"]])[-1:] == [group]]
        return hits[:1]
    qualified, bare = [], []
    for e in entries:
        if item not in e["name"]:
            continue
        segs = _segments(e["path"])
        if segs and segs[-1] == item:
            (qualified if group in segs[:-1] else bare).append(e)
    if qualified:
        return qualified
    same = {(e["percent"], e["covered"], e["total"]) for e in bare}
    return bare[:1] if len(same) == 1 else []


def overall(entries, source):
    """{"percent", "covered", "total"} of the whole report, or None: its top line, else the
    covergroups together."""
    groups = {}
    for e in entries:
        name = _segments([e["name"]])[-1:]
        if name and name[0] in source and e["total"]:
            groups.setdefault(name[0], e)
    total = sum(e["total"] for e in groups.values())
    top = max((e for e in entries if e["total"] and e["percent"] is not None),
              key=lambda e: e["total"], default=None)
    if top is not None and top["total"] >= total:
        return {k: top[k] for k in ("percent", "covered", "total")}
    if not total:
        return None
    return {"percent": sum(e["percent"] for e in groups.values()) / len(groups),
            "covered": sum(e["covered"] for e in groups.values()), "total": total}


def missing_cases(entries, source):
    """{(covergroup, item): [{"name", "note", "entry"}]}: the bins that are not hit.

    A report may list groups, items and bins without nesting them, so a bin's place comes from
    the sources; where several items have a bin of that name, from the lines before it."""
    where, percent = {}, {}
    for g, items in source.items():
        for i, bins in items.items():
            found = find(entries, g, i)
            percent[(g, i)] = found[0]["percent"] if found else None
            for b in bins:
                where.setdefault(b, []).append((g, i))
    out, group, item = {}, None, None
    for e in entries:
        segs = _segments([e["name"]])
        name = segs[-1] if segs else ""
        if name in source:
            group, item = name, None
            continue
        homes = [g for g in source if name in source[g]]
        if homes:
            group, item = (group if group in homes else homes[0]), name
            continue
        if e["percent"] is None or e["percent"] >= 100:
            continue
        places = where.get(name, [])
        if (group, item) in places:
            place = (group, item)
        elif places:
            place = next((p for p in places if percent[p] is not None and percent[p] < 100), places[0])
        elif item is not None and not e["covered"] and e["total"] in (None, 1):
            place = (group, item)          # an automatic bin: no name in the sources
        else:
            continue                       # a total of something else (an instance, the top)
        cases = out.setdefault(place, [])
        if all(c["name"] != e["name"] for c in cases):
            cases.append({"name": e["name"], "note": source[place[0]][place[1]].get(name, ""), "entry": e})
    return out


def _status(percent):
    if percent is None:
        return "not in report"
    if percent >= 100.0:
        return "hit"
    if percent <= 0.0:
        return "missed"
    return "partial"


def per_id(al_ids, tags, entries):
    """al_coverage list (same shape the debug runner returns) + the source of each."""
    out = []
    for aid in al_ids:
        items = tags.get(aid, [])
        if not items:
            out.append({"al_id": aid, "status": "no coverage", "percent": None,
                        "detail": "no coverpoint, cross or covergroup carries this AL tag"})
            continue
        parts, missing = [], []
        for it in items:
            hits = find(entries, it["group"], it["item"])
            label = it["group"] + ("." + it["item"] if it["item"] else "")
            if not hits:
                missing.append(f"{label} ({it['file']}:{it['line']})")
                continue
            e = hits[0]
            parts.append((label, e["percent"], e["covered"], e["total"]))
        if missing and not parts:
            out.append({"al_id": aid, "status": "not in report", "percent": None,
                        "detail": "tagged but not found in the report: " + ", ".join(missing)})
            continue
        known = [p for _, p, _, _ in parts if p is not None]
        percent = round(sum(known) / len(known), 2) if known else None
        status = _status(percent)
        if missing and status == "hit":
            status = "partial"
        detail = "; ".join(f"{l} {p:.1f}%" + (f" ({c}/{t})" if t else "")
                           for l, p, c, t in parts if p is not None)
        if missing:
            detail += "; not in report: " + ", ".join(missing)
        out.append({"al_id": aid, "status": status, "percent": percent, "detail": detail})
    return out


# ---------------------------------------------------------------------------
# Which report: only one vai_sim made
# ---------------------------------------------------------------------------
def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def _calls(project):
    journal = project.path(".vai", "sim_calls.jsonl")
    calls = []
    if os.path.exists(journal):
        with open(journal) as f:
            for line in f:
                try:
                    calls.append(json.loads(line))
                except ValueError:
                    continue
    return calls


def last_failure(project, since=None):
    """(when, why) if the newest `coverage` call failed, else None."""
    calls = [c for c in _calls(project) if c.get("cmd") == "coverage"
             and (since is None or c.get("start", 0) >= since)]
    if not calls or calls[-1].get("rc") == 0:
        return None
    c = calls[-1]
    return c.get("start", 0), (c.get("error") or c.get("refused")
                               or "no reason was recorded; run `vai_sim.py coverage` again to see it")


def latest_report(project, since=None):
    """(path, journal entry) of the newest genuine coverage report, or (None, reason)."""
    if not os.path.exists(project.path(".vai", "sim_calls.jsonl")):
        return None, "no sim journal"
    calls = _calls(project)
    calls = [c for c in calls if c.get("cmd") == "coverage" and c.get("rc") == 0
             and c.get("reports") and (since is None or c.get("start", 0) >= since)]
    if not calls:
        return None, "no passing coverage call with a report in the sim journal"
    call = calls[-1]
    for key in ("detail", "summary"):
        rep = call["reports"].get(key)
        if rep and os.path.exists(rep["path"]):
            if sha256(rep["path"]) != rep["sha256"]:
                return None, f"{rep['path']} changed after vai_sim wrote it"
            return rep["path"], call
    return None, "the journaled report files are gone"


def evaluate(project, al_ids, since=None):
    """Manager's al_coverage from the latest genuine report, or (None, reason)."""
    path, call = latest_report(project, since)
    if path is None:
        return None, call
    with open(path, encoding="utf-8", errors="replace") as f:
        entries = parse(f.read())
    if not entries:
        return None, f"{path}: no coverage lines recognised (report layout?)"
    tags = tag_map(project)
    result = per_id(al_ids, tags, entries)
    if tags and all(r["status"] in ("not in report", "no coverage") for r in result):
        return None, (f"{path}: none of the tagged covergroups/coverpoints matched the report "
                      "(report layout?)")
    return {"report": path, "entries": len(entries), "al_coverage": result}, None
