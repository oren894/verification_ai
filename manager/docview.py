"""Document pages (VP, AL, spec): section cards, a summary, chips, question hovers, scrollspy.

Works on the HTML that web.markdown() makes, so every document gets it; the summary is per kind.
"""

import html
import os
import re

AL_ID = re.compile(r"\b[A-Z][A-Z0-9]{1,}(?:[-_][A-Z0-9]+)*[-_]\d{2,4}\b")
Q_ID = re.compile(r"\bQ\d{1,4}\b")
CHIPS = {}  # the document style has no chips: words stay words
SKIP = ("pre", "code", "svg", "a", "script", "style", "summary", "h1", "h2", "h3", "h4", "h5")

CSS = """
/* the engineering-document look: white sheet, blue section bars, blue-header tables */
.sheet{max-width:980px;margin:0 auto;background:#fff;border:1px solid #e3e7ee;border-radius:6px;
  box-shadow:0 8px 28px -14px rgba(15,23,42,.25);padding:44px 56px 56px;
  font-family:var(--read,Arial),Arial,sans-serif;color:#1f2733;font-size:16px;line-height:1.7}
.cover{text-align:center;padding:26px 0 30px;margin-bottom:26px;border-bottom:1px solid #e3e7ee}
.cover h1{font-size:34px;line-height:1.2;margin:0 0 12px;color:#1f4e89;font-weight:700;letter-spacing:0}
.cover .l1{font-size:16.5px;color:#333}.cover .l2{font-size:13px;color:#555;margin-top:6px}
.cover .acts{margin-top:16px;display:flex;gap:8px;justify-content:center}
.cover .acts a{font-size:12.5px;color:#1f4e89;border:1px solid #c5d3e8;border-radius:4px;padding:5px 12px;text-decoration:none}
.cover .acts a:hover{background:#f3f6fb}
.glance{margin:0 0 24px}.glance td{text-align:center;font-size:20px;font-weight:700;color:#1f4e89}
.glance td.warn{color:#b45309}.glance th{text-align:center}
.sheet .prose{font-size:16px;color:#1f2733}
.sheet .prose h3{background:#1f4e89;color:#fff;font-size:18.5px;font-weight:700;margin:30px 0 12px;
  padding:7px 10px;border:0;border-radius:0;scroll-margin-top:12px;letter-spacing:0}
.sheet .prose h3:first-child{margin-top:0}
.sheet .prose h4{color:#1f4e89;font-size:16px;font-weight:700;margin:22px 0 8px;padding-bottom:4px;
  border-bottom:1.5px solid #1f4e89;scroll-margin-top:12px}
.sheet .prose h5,.sheet .prose h6{color:#2e75b6;font-size:14.5px;font-weight:700;margin:16px 0 4px}
.sheet .prose p{margin:7px 0}.sheet .prose li{margin:3px 0}
.sheet .prose code{font:12.5px/1.4 "DejaVu Sans Mono",Menlo,Consolas,monospace;background:#eef1f5;color:#1f2937;
  padding:1px 4px;border-radius:2px;border:0}
.sheet .tw,.sheet .twrap{overflow-x:auto;margin:10px 0 12px;border:0;border-radius:0;background:none;max-height:none}
.sheet .prose p,.sheet .prose li{line-height:1.7}
.sheet tr:last-child td{border-bottom:1px solid #c5cdd8}
.sheet table{border-collapse:collapse;width:100%;font-size:14.5px;border:1px solid #c5cdd8;border-radius:0}
.sheet th{position:static;background:#1f4e89;color:#fff;text-transform:none;letter-spacing:0;font-size:13.5px;
  font-weight:700;padding:7px 8px;border:1px solid #1f4e89;text-align:left}
.sheet td{padding:6px 8px;border:1px solid #c5cdd8;vertical-align:top;background:#fff}
.sheet tbody tr:nth-child(odd) td{background:#f5f8fc}
.sheet tbody tr:hover td{background:#eaf1fb}
.sheet td:first-child{white-space:nowrap}
.sheet .prose blockquote{margin:12px 0;padding:9px 12px;background:#fff3d4;border:1px solid #d4a72c;border-left-width:1px;
  border-radius:0;color:#3d2c00}
.sheet .prose blockquote b:first-child,.sheet .prose blockquote strong:first-child{color:#8a5a00}
.sheet .prose blockquote.assume::before{content:"Pending confirmation";display:block;font-weight:700;color:#8a5a00;
  font-size:13.5px;margin-bottom:2px}
.sheet .prose pre{background:#f6f8fb;color:#1f2937;border:1px solid #d7dde6;border-radius:0;position:relative}
.sheet .prose pre .copy{position:absolute;top:6px;right:6px;font:600 11px Arial;padding:2px 8px;border-radius:3px;
  border:1px solid #c5cdd8;background:#fff;color:#1f4e89;cursor:pointer;opacity:0}
.sheet .prose pre:hover .copy{opacity:1}
.idp{font:12.5px/1.4 "DejaVu Sans Mono",Menlo,Consolas,monospace;background:#e8eef8;color:#1f4e89;padding:1px 4px;
  border-radius:2px;white-space:nowrap}
.qref{font:700 12.5px/1.4 "DejaVu Sans Mono",Menlo,Consolas,monospace;background:#fff3d4;color:#8a5a00;padding:1px 4px;
  border-radius:2px;white-space:nowrap;cursor:help;text-decoration:none!important}
.qref.self{background:#efe9fb;color:#5b21b6}
.sheet .vai-diagram{border:1px solid #d7dde6;border-radius:0;box-shadow:none}
.doc2{display:grid;grid-template-columns:210px minmax(0,1fr);gap:20px;align-items:start}
.doc2 .toc{position:sticky;top:16px;max-height:calc(100vh - 32px);overflow:auto;background:#fff;border:1px solid #e3e7ee;
  border-radius:6px;padding:12px 8px;font-family:Arial,"Liberation Sans",sans-serif}
.doc2 .toc a.on{background:#1f4e89;color:#fff}
.dfilter{position:sticky;top:0;z-index:5;display:flex;gap:10px;align-items:center;padding:8px 0;margin:0 auto 8px;
  max-width:980px;background:linear-gradient(var(--bg) 80%,transparent)}
.dfilter input{flex:1;max-width:420px}
/* the attribute list: a colour per group, rows easy to tell apart, plain-word statuses */
.sheet.al .prose h3{background:var(--acc,#1f4e89);border-radius:8px 8px 0 0;padding:10px 14px;margin-bottom:0}
.sheet.al .tw{margin-top:0;border-top:4px solid var(--acc,#1f4e89)}
.sheet.al th{background:var(--accl,#eaf1fb);color:var(--acc,#1f4e89);border-color:var(--accb,#c5cdd8);font-size:13px}
.sheet.al td{border-color:#e1e6ee}
.sheet.al tbody tr:nth-child(odd) td{background:#fff}
.sheet.al tr.attr td{background:#fff;border-top:2px solid var(--accb,#c5cdd8)}
.sheet.al tr.attr td:nth-child(2){font-weight:600;color:#14202e}
.sheet.al tr.cont td{background:#fafbfd;color:#4a5668;border-top:0}
.sheet.al tr.cont td:last-child::before{content:"↳ ";color:var(--acc,#1f4e89);font-weight:700}
.sheet.al tr.sys td{background:#fff8e6}
.sheet.al tbody tr:hover td{background:var(--accl,#eaf1fb)}
.sheet.al .id,.sheet.al .idp{background:var(--accl,#eaf1fb);color:var(--acc,#1f4e89);border:1px solid var(--accb,#c5cdd8);
  font-weight:700;border-radius:6px;padding:2px 7px}
.sheet.al .id .idp{background:none;border:0;padding:0}
.rules{display:grid;gap:10px;padding:12px;background:var(--accl,#eaf1fb);border:1px solid var(--accb,#c5cdd8);
  border-top:0;border-radius:0 0 8px 8px;margin-bottom:22px}
.rule{background:#fff;border:1px solid var(--accb,#c5cdd8);border-left:5px solid var(--acc,#1f4e89);border-radius:8px;
  padding:12px 16px}
.rule.sys{border-left-color:#d4a72c;background:#fffbf0}
.rule .rh{display:flex;gap:12px;align-items:baseline}
.rule .rt{font-size:16.5px;font-weight:600;color:#14202e;line-height:1.5}
.rule .rchips{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:8px 0 0}
.rule .rk{font-size:12.5px;color:#64748b;margin-left:10px}.rule .rk:first-child{margin-left:0}
.rule .rn{margin-top:8px;font-size:15px;color:#334155;background:#f8fafc;border-radius:6px;padding:6px 10px}
.rule .rmeta{font-size:13px;color:#64748b;margin-top:4px}
.rule .cases{margin-top:10px;border-top:1px dashed #e2e8f0;padding-top:8px}
.rule .cases b{font-size:13px;color:var(--acc,#1f4e89);letter-spacing:.02em}
.rule .cases ul{margin:4px 0 0;padding:0;list-style:none;display:grid;gap:3px}
.rule .cases li{display:flex;gap:9px;align-items:center;font-size:15px;color:#334155}
.cp{flex:none;width:10px;height:10px;border-radius:50%;background:#cbd5e1}
.cp.high{background:#ef4444}.cp.medium{background:#f59e0b}.cp.low{background:#94a3b8}
.sheet.al .prose h3{border-radius:8px 8px 0 0;margin-bottom:0}
.asm{background:#fff1cc;color:#7a4b00;border-radius:4px;padding:0 5px;font-weight:700;font-size:.92em}
.howto{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px;margin:0 0 26px}
.howto div{border:1px solid #e3e7ee;border-radius:10px;padding:11px 13px;background:#fbfcfe;font-size:14.5px;line-height:1.5}
.howto b{display:block;margin-bottom:3px;color:#1f4e89;font-size:14.5px}
.howto .chip{margin:2px 2px 0 0}
.sheet .glance td{font-size:24px}
@media (max-width:1100px){.doc2{grid-template-columns:1fr}.doc2 .toc{position:static}.sheet{padding:28px 22px}}
@media print{.side,.toc,.dfilter,.cover .acts,.copy,.top{display:none!important}.doc2{display:block}
  .main{padding:0!important}.sheet{border:0;box-shadow:none;padding:0;max-width:none}
  .cover{min-height:85vh;display:flex;flex-direction:column;justify-content:center;border:0;break-after:page}
  .sheet .prose h3{break-after:avoid;print-color-adjust:exact;-webkit-print-color-adjust:exact}
  .sheet th,.sheet td,.sheet blockquote,.idp,.qref{print-color-adjust:exact;-webkit-print-color-adjust:exact}
  .sheet tr{break-inside:avoid}}
"""

JS = r"""
(function(){
  var links=[].slice.call(document.querySelectorAll('.toc a'));
  var heads=links.map(function(a){return document.getElementById(a.getAttribute('href').slice(1))}).filter(Boolean);
  function spy(){var y=window.scrollY+90,cur=null;heads.forEach(function(h){if(h.getBoundingClientRect().top+window.scrollY<=y)cur=h.id});
    links.forEach(function(a){a.classList.toggle('on',a.getAttribute('href')==='#'+cur)})}
  window.addEventListener('scroll',spy,{passive:true});spy();
  document.querySelectorAll('.prose pre').forEach(function(p){var b=document.createElement('button');b.className='copy';
    b.type='button';b.textContent='Copy';b.onclick=function(){navigator.clipboard&&navigator.clipboard.writeText(
    p.innerText.replace(/Copy$/,''));b.textContent='Copied';setTimeout(function(){b.textContent='Copy'},1200)};p.appendChild(b)});
})();
"""


def _sections_md(md):
    """[(heading, body)] of the level-2 sections of a markdown text."""
    out, cur, body = [], None, []
    for line in md.splitlines():
        if line.startswith("## "):
            if cur is not None:
                out.append((cur, "\n".join(body)))
            cur, body = line[3:].strip(), []
        elif cur is not None:
            body.append(line)
    if cur is not None:
        out.append((cur, "\n".join(body)))
    return out


def _table_rows(text):
    """Data rows of the markdown tables in a text (header and separator lines not counted)."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("|")]
    seps = sum(1 for ln in lines if re.fullmatch(r"[|:\-\s]+", ln))
    return max(0, len(lines) - 2 * seps)


def _find(secs, *words):
    for h, b in secs:
        if any(w in h.lower() for w in words):
            return b
    return ""


def summary(name, md):
    """[(label, value, hint, warn)] for the stats row."""
    secs = _sections_md(md)
    ids = set(AL_ID.findall(md))
    qs = set(Q_ID.findall(md))
    tbd = len(re.findall(r"\bTBD\b", md)) + len(re.findall(r"pending confirmation", md, re.I))
    if name == "vp":
        tests = _table_rows(_find(secs, "test list"))
        cov = _table_rows(_find(secs, "coverage"))
        files = _table_rows(_find(secs, "manifest"))
        agents = _table_rows(_find(secs, "agents"))
        return [("Sections", len(secs), "", False), ("Tests", tests, "", False),
                ("Coverage rows", cov, "", False), ("AL IDs", len(ids), "referenced", False),
                ("Agents", agents, "", False), ("Files to build", files, "", False),
                ("Spec decisions", len(qs), "Qn cited", False), ("Pending / TBD", tbd, "", tbd > 0)]
    if name == "al":
        attrs = cases = high = impl = chk = 0
        for line in md.splitlines():
            if not line.strip().startswith("|") or re.fullmatch(r"[|:\-\s]+", line.strip()):
                continue
            c = [x.strip() for x in line.strip().strip("|").split("|")]
            if len(c) < 9 or c[0].lower() == "id":
                continue
            if c[-1]:
                cases += 1
            if c[0] and c[4]:
                attrs += 1
                high += c[4].lower() == "high"
                impl += c[6].upper() in ("V", "✓")
                chk += c[7].upper() in ("V", "✓")
        return [("Groups", len(secs), "", False), ("Rules", attrs, "", False),
                ("Test situations", cases, "", False), ("High priority", high, "", False),
                ("Built", f"{impl}/{attrs}" if attrs else "0", "", False),
                ("Checked", f"{chk}/{attrs}" if attrs else "0", "", False),
                ("Spec answers used", len(qs), "", False), ("To confirm", tbd, "", tbd > 0)]
    return [("Sections", len(secs), "", False), ("Questions cited", len(qs), "", False),
            ("Pending / TBD", tbd, "", tbd > 0)]


def _decorate_text(t, qinfo, in_td, seen=None):
    if seen is not None:
        import plain
        t = plain.explain_terms(t, seen)
    t = AL_ID.sub(lambda m: f"<span class='idp'>{m.group(0)}</span>", t)

    def q(m):
        info = qinfo.get(m.group(0))
        if not info:
            return f"<span class='qref' title='not in this project&#39;s questions'>{m.group(0)}</span>"
        cls = "qref self" if info.get("self") else "qref"
        return (f"<a class='{cls}' href='/doc?name=spec_decisions_trace' title='{html.escape(info['tip'], quote=True)}'>"
                f"{m.group(0)}</a>")
    t = Q_ID.sub(q, t)
    if in_td:
        word = t.strip().lower()
        if word in CHIPS:
            return f"<span class='dchip {CHIPS[word]}'>{t.strip()}</span>"
    return t


def decorate(content, qinfo):
    """ID pills, question hovers and chips in the text parts of the HTML (never inside code)."""
    parts = re.split(r"(<[^>]+>)", content)
    stack = []
    in_td = False
    seen = set()          # each glossary word is explained once per page
    for i, p in enumerate(parts):
        if p.startswith("<"):
            m = re.match(r"<(/?)([a-zA-Z0-9]+)", p)
            if m:
                tag = m.group(2).lower()
                if tag in SKIP and not p.endswith("/>"):
                    if m.group(1):
                        if stack and stack[-1] == tag:
                            stack.pop()
                    else:
                        stack.append(tag)
                if tag == "td":
                    in_td = not m.group(1)
            continue
        if p and not stack:
            parts[i] = _decorate_text(p, qinfo, in_td, seen)
    return "".join(parts)


def sectioned(content):
    """The body in document form: the title goes (it is on the cover), tables scroll, assumptions boxed."""
    content = re.sub(r"<h2[^>]*>.*?</h2>", "", content, count=1, flags=re.S)
    content = re.sub(r"<blockquote>(\s*<p>)?\s*(Assumption)", r"<blockquote class='assume'>\1\2", content)
    return f"<div class='prose'>{content}</div>"


# a colour per AL group: (strong, light, border)
GROUP_COLOURS = [("#1f4e89", "#eaf1fb", "#bcd0ea"), ("#0f766e", "#e6f6f3", "#a7ddd3"),
                 ("#7c3aed", "#f1ebfe", "#cdb9f7"), ("#b45309", "#fdf1e3", "#f0cf9f"),
                 ("#be185d", "#fdeaf3", "#f3b6d1"), ("#15803d", "#e9f7ee", "#a9dcb9"),
                 ("#0369a1", "#e6f3fb", "#a6d2ee"), ("#9f1239", "#fdecef", "#f1b3bf"),
                 ("#4d7c0f", "#f0f7e4", "#c3dd9a"), ("#6d28d9", "#efe9fd", "#c8b6f5")]


def al_colours(content):
    """The attribute list in colour: every group section gets its own colour; an attribute's first
    row is bold, its further coverage cases are lighter rows under it; the SYS assumptions are amber."""
    parts = re.split(r"(?=<h3[\s>])", content)
    out = []
    for i, part in enumerate(parts):
        if not part.startswith("<h3"):
            out.append(part)
            continue
        strong, light, border = GROUP_COLOURS[(i - 1) % len(GROUP_COLOURS)] if i else GROUP_COLOURS[0]
        sys_ = bool(re.match(r"<h3[^>]*>\s*(?:<[^>]+>)*\s*SYS\b", part))
        part = f"<div class='grp' style='--acc:{strong};--accl:{light};--accb:{border}'>{part}</div>"

        def row(m):
            cells = re.findall(r"<td[^>]*>(.*?)</td>", m.group(0), re.S)
            if not cells:
                return m.group(0)
            first = re.sub(r"<[^>]+>", "", cells[0]).strip()
            cls = "sys" if sys_ else ("attr" if first else "cont")
            return m.group(0).replace("<tr>", f"<tr class='{cls}'>", 1)
        part = re.sub(r"<tr>.*?</tr>", row, part, flags=re.S)
        part = re.sub(r"<div class='tw'>\s*<table>.*?</table>\s*</div>", lambda m: _rule_cards(m.group(0), sys_),
                      part, flags=re.S)
        out.append(part)
    html_ = "".join(out)
    return re.sub(r"\b(Assumption|Assumed|TBD)\b(:?)", r"<span class='asm'>\1\2</span>", html_)


def _rule_cards(table, sys_):
    """An AL table as cards: one card per rule, its test situations listed inside it."""
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S)
    body = [re.findall(r"<td[^>]*>(.*?)</td>", r, re.S) for r in rows]
    body = [c for c in body if c]
    if not body or any(len(c) < 9 for c in body):
        return table                       # not the AL's nine columns: keep the table

    def txt(h):
        return re.sub(r"<[^>]+>", "", h).strip()
    cards, cur = [], None
    for c in body:
        if txt(c[0]):
            cur = {"c": c, "cases": []}
            cards.append(cur)
        if cur is not None and txt(c[8]):
            cur["cases"].append((c[5], c[8]))
    out = ""
    for r in cards:
        c = r["c"]
        if sys_:
            out += (f"<div class='rule sys'><div class='rh'>{c[0]}<div class='rt'>{c[1]}</div></div>"
                    + (f"<div class='rmeta'>Spec {c[3]}</div>" if txt(c[3]) else "") + "</div>")
            continue
        chips = ""
        for label, cell in (("Importance", c[4]), ("Built", c[6]), ("Checked", c[7])):
            if txt(cell):
                chips += f"<span class='rk'>{label}</span>{cell}"
        cases = "".join(f"<li><span class='cp {txt(p).lower()}' title='{txt(p)} priority'></span>{t}</li>"
                        for p, t in r["cases"])
        out += (f"<div class='rule'><div class='rh'>{c[0]}<div class='rt'>{c[1]}</div></div>"
                f"<div class='rchips'>{chips}" + (f"<span class='rk'>Spec</span>{c[3]}" if txt(c[3]) else "") + "</div>"
                + (f"<div class='rn'>{c[2]}</div>" if txt(c[2]) else "")
                + (f"<div class='cases'><b>Must be seen in the tests ({len(r['cases'])})</b><ul>{cases}</ul></div>"
                   if cases else "") + "</div>")
    return f"<div class='rules'>{out}</div>"


def al_howto():
    """How to read the attribute list, in plain words."""
    return ("<div class='howto'>"
            "<div><b>One card = one rule</b>Each card is something the block must do. Its ID "
            "(like <span class='idp'>CNT-01</span>) never changes.</div>"
            "<div><b>Must be seen in the tests</b>The situations the tests must really create to show the rule "
            "holds (the coverage cases). The dot is its priority.</div>"
            "<div><b>Priority</b><span class='chip red'>High</span> the block cannot work without it · "
            "<span class='chip amber'>Medium</span> useful, easy to check · "
            "<span class='chip gray'>Low</span> minor or hard to check</div>"
            "<div><b>Implemented / Checked</b><span class='chip green'>✓ yes</span> the test bench does it · "
            "<span class='chip gray'>✗ not yet</span> still to do</div>"
            "<div><b>Amber marks</b><span class='asm'>Assumption</span> something the spec does not say; "
            "the team assumed it until you confirm. <span class='qref'>Q3</span> = the question it answers "
            "(hover it).</div></div>")


def hero(title, name, md, rel, gate, project=None, mtime=None):
    """The cover: centred blue title, subtitle, meta line; then the plan at a glance."""
    import time as _t
    first = re.search(r"^# (.+)$", md, re.M)
    kind = {"vp": "UVM Verification Environment", "al": "Attribute List", "spec": "Verification Specification"}
    l1 = kind.get(name, title) + (f"  |  gate: {gate}" if gate else "")
    meta = []
    if project is not None:
        meta.append(f"Project: {project.cfg.get('project_name') or project.block + '_env'}")
        try:
            meta.append("Source specs: " + ", ".join(os.path.basename(p) for p in project.specs()[:4]))
        except Exception:
            pass
    if mtime:
        meta.append(_t.strftime("%d %B %Y, %H:%M", _t.localtime(mtime)))
    meta.append(rel)
    stats = summary(name, md)
    glance = ("<div class='twrap glance'><table><thead><tr>" + "".join(f"<th>{html.escape(k)}</th>" for k, *_ in stats)
              + "</tr></thead><tbody><tr>"
              + "".join(f"<td class='{'warn' if w else ''}'>{v}</td>" for _, v, _, w in stats)
              + "</tr></tbody></table></div>")
    return (f"<div class='cover'><h1>{html.escape(first.group(1) if first else title)}</h1>"
            f"<div class='l1'>{html.escape(l1)}</div>"
            f"<div class='l2'>{'  |  '.join(html.escape(m) for m in meta)}</div>"
            f"<div class='acts'><a href='/raw?name={name}' download>Download .md</a>"
            f"<a href='javascript:window.print()'>Print / PDF</a></div></div>" + glance)
