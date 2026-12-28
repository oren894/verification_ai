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
.glance td.warn{color:#b45309}
.glance td small{display:block;font-size:11.5px;font-weight:400;color:#64748b;line-height:1.3;margin-top:3px}.glance th{text-align:center}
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
/* the attribute list: the team's Excel AL layout (one table, a row per group, a rule's cells merged
   over its coverage rows), drawn calmer: light grid, soft fills, long text left, colour as small tags */
.alx{border-collapse:separate;border-spacing:0;width:100%;font-size:14.5px;margin:6px 0 24px;
  border:1px solid #cfd6e0;border-radius:10px}
.sheet .alx th,.sheet .alx td{border:0;border-right:1px solid #e3e8ef;border-bottom:1px solid #e3e8ef;
  padding:8px 9px;text-align:center;vertical-align:middle;color:#1f2733;white-space:normal;line-height:1.5}
.sheet .alx th:last-child,.sheet .alx td:last-child{border-right:0}
.sheet table.alx tbody tr td{background:#fff}
.sheet .alx th{background:#f3f6fa;color:#334155;font-weight:700;font-size:13px;letter-spacing:.01em;
  border-bottom:2px solid #cfd6e0;position:sticky;top:calc(var(--stick,0px) - 1px);z-index:4;
  box-shadow:0 -8px 0 #fff,0 2px 4px -2px rgba(15,23,42,.18)}
.sheet .alx th:first-child{border-top-left-radius:10px}.sheet .alx th:last-child{border-top-right-radius:10px}
.sheet .alx tr.band td{background:#e8effa!important;color:#1f4e89;font-weight:700;font-size:15px;text-align:left;
  padding:8px 14px;border-left:4px solid #1f4e89;border-bottom:1px solid #cfd6e0;scroll-margin-top:60px}
.sheet .alx td.rid{background:#fdf3ea!important;color:#9a4a12;font-weight:700;white-space:nowrap;
  font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13.5px}
.sheet .alx tbody.sys td.rid{background:#f1f3f6!important;color:#475569}
.sheet .alx tbody.sys td.att{color:#475569;font-style:italic}
.sheet .alx td.att{text-align:left;font-weight:600;min-width:190px}
.sheet .alx td.nt{text-align:left;color:#475569;font-size:14px;min-width:110px}
.sheet .alx td.cov{text-align:left;min-width:140px}
.sheet .alx tbody.att tr:first-child td{border-top:1px solid #cfd6e0}
.sheet .alx .tag{display:inline-block;white-space:nowrap;min-width:58px;padding:2px 10px;border-radius:999px;font-size:13px;font-weight:700}
.sheet .alx .tag.p-high{background:#fde2e1;color:#b42318}
.sheet .alx .tag.p-medium{background:#fef0c7;color:#a15c07}
.sheet .alx .tag.p-low{background:#e7f6ec;color:#2b7a47}
.sheet .alx .tag.v{background:#dcf5e5;color:#13703d;min-width:0}
.sheet .alx .tag.x{background:#eef1f5;color:#64748b;min-width:0}
.sheet .alx .tag.w{background:#efe7fd;color:#6d28d9;min-width:0}
.sheet .alx .tag.part{background:#fef0c7;color:#a15c07;min-width:0}
.sheet .alx .tag.bad{background:#fde2e1;color:#b42318;min-width:0}
.sheet .alx td.chk{min-width:120px}.sheet .alx tbody.open td.chk{background:#fffdf5!important}
.sheet .alx .miss{list-style:none;margin:6px 0 0;padding:0;text-align:left;font-size:13px;line-height:1.4;color:#92400e}
.sheet .alx .miss li{margin:0 0 3px}
.sheet .alx tbody.att{scroll-margin-top:110px}.sheet .alx tbody.att:target td{box-shadow:inset 0 2px 0 #60a5fa}
.only .alx tbody.att:not(.open),.only .alx tbody.band{display:none}
.alcov{max-width:1320px;display:grid;grid-template-columns:auto minmax(120px,1fr) auto;gap:8px 20px;align-items:center;
  background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 20px;margin:0 0 12px}
.alcov b.p{font-size:26px;letter-spacing:-.02em;font-variant-numeric:tabular-nums}.alcov .bar{margin:0}
.alcov .t{grid-column:1/-1;color:#56657a;font-size:14.5px}
.alcov label{display:flex;gap:8px;align-items:center;cursor:pointer}
@media (max-width:700px){.alcov{grid-template-columns:1fr}}
.sheet table.alx tbody.att:hover tr td{background:#f8fafd}
.sheet.al{max-width:1320px;padding:40px 32px 48px}
.dfilter.alf{max-width:1320px;background:var(--bg);margin-bottom:0;padding:8px 0 10px}
.sheet .alx .idp,.sheet .alx .id{background:none;border:0;padding:0;font:inherit;color:inherit}
.asm{font-weight:700;color:#9a6700}
@media (max-width:1100px){.doc2{grid-template-columns:1fr}.doc2 .toc{position:static}.sheet{padding:28px 22px}}
@media print{.side,.toc,.dfilter,.cover .acts,.copy,.top{display:none!important}.alcov{display:none}.doc2{display:block}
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
  var f=document.querySelector('.dfilter'),t=document.querySelector('.alx');
  if(f&&t){var set=function(){t.style.setProperty('--stick',f.offsetHeight+'px')};set();window.addEventListener('resize',set);}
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


def summary(name, md, live=None):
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
        if live:
            impl = sum(1 for s in live.values() if s["implemented"] == "yes")
            chk = sum(1 for s in live.values() if s["checked"] == "hit")
        return [("Groups", len(secs), "sections of the list (SYS, one per area)", False),
                ("Rules", attrs, "things the block must do (with a priority)", False),
                ("Test situations", cases, "coverage cases the tests must create", False),
                ("High priority", high, "rules the block cannot work without", False),
                ("Built", f"{impl}/{attrs}" if attrs else "0", "rules the test bench already checks (V)", False),
                ("Checked", f"{chk}/{attrs}" if attrs else "0", "rules whose coverage was really reached (V)", False),
                ("Spec answers used", len(qs), "questions (Qn) whose answer is used here", False),
                ("To confirm", tbd, "TBD or assumptions still to confirm", tbd > 0)]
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


def _txt(h):
    return re.sub(r"<[^>]+>", "", h).strip()


def _flag(h):
    """Class for a priority or V / X cell, like the fills of the Excel AL."""
    t = _txt(h).lower().replace("✓", "v").replace("✗", "x")
    t = {"✓ yes": "v", "yes": "v", "v yes": "v", "x not yet": "x", "not yet": "x", "no": "x"}.get(t, t)
    if t in ("high", "medium", "low"):
        return f"p-{t}", t.capitalize()
    if t in ("v", "x", "w"):
        return t, t.upper()
    return "", None


def _live_cell(st):
    """The Checked cell from the newest coverage report: the percentage and the missing cases."""
    word, cls = {"hit": ("✓ Covered", "v"), "missed": ("0%", "bad"), "no coverage": ("Not measured", "bad"),
                 "not in report": ("Not in report", "bad"), "waived": ("Waived", "w")}.get(
        st["checked"], (st["percent"], "part"))
    out = f"<span class='tag {cls}'>{html.escape(word)}</span>"
    names = "".join(f"<li>{html.escape(n)}</li>" for n in st["missing"][:6])
    if names:
        more = len(st["missing"]) - 6
        out += f"<ul class='miss'>{names}{f'<li>and {more} more</li>' if more > 0 else ''}</ul>"
    return out


def al_table(content, live=None):
    """The attribute list as one table, like the team's Excel AL: a light-blue row per group, each rule's
    ID / attribute / notes / priority / implemented / checked merged down over its coverage cases. `live`: {AL ID: status} from covview.rule_status, shown in
    place of the Implemented / Checked letters, which the file gets only at the end of closure."""
    live = live or {}
    parts = re.split(r"(?=<h3[\s>])", content)
    head, bodies, rest = None, [], []
    pre = parts[0]
    for part in parts[1:]:
        m = re.match(r"<h3([^>]*)>(.*?)</h3>", part, re.S)
        t = re.search(r"<div class='tw'>\s*<table>(.*?)</table>\s*</div>", part, re.S)
        rows = [re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)
                for r in re.findall(r"<tr[^>]*>(.*?)</tr>", t.group(1), re.S)] if t else []
        rows = [r for r in rows if r]
        if not (m and rows and all(len(r) >= 9 for r in rows)):
            rest.append(part)
            continue
        if head is None:
            head = re.findall(r"<th(?:\s[^>]*)?>(.*?)</th>", t.group(1), re.S)[:9]
        ida = re.search(r"id=['\"]([^'\"]+)", m.group(1))
        title = _txt(m.group(2))
        sys_ = bool(re.match(r"SYS\b", title))
        out = (f"<tbody class='band'><tr class='band'><td colspan='9'"
               + (f" id='{ida.group(1)}'" if ida else "") + f">{m.group(2)}</td></tr></tbody>")
        groups, cur = [], None
        for r in rows:
            if _txt(r[0]) or cur is None:
                cur = []
                groups.append(cur)
            cur.append(r)
        for g in groups:
            n = len(g)
            span = f" rowspan='{n}'" if n > 1 else ""
            first = g[0]
            st = live.get(_txt(first[0]))

            def cell(h, cls="", rs=""):
                fcls, word = _flag(h)
                shown = {"V": "✓ Yes", "X": "✗ Not yet", "W": "Waived"}.get(word, word)
                inner = f"<span class='tag {fcls}'>{shown}</span>" if word else h
                return f"<td{rs}" + (f" class='{cls}'" if cls else "") + f">{inner}</td>"
            body = ""
            for i, r in enumerate(g):
                body += "<tr>"
                if i == 0:
                    body += (cell(f"{_txt(first[0])}", "rid", span) + cell(first[1], "att", span)
                             + cell(first[2], "nt", span) + cell(first[3], "", span) + cell(first[4], "", span))
                body += cell(r[5])
                if i == 0:
                    if st:
                        body += (cell("V" if st["implemented"] == "yes" else "X", "", span)
                                 + f"<td{span} class='chk'>{_live_cell(st)}</td>")
                    else:
                        body += cell(first[6], "", span) + cell(first[7], "", span)
                body += cell(r[8], "cov") + "</tr>"
            cls = "att" + (" sys" if sys_ else "") + (" open" if st and st["checked"] not in ("hit", "waived") else "")
            anchor = f" id='al-{_txt(first[0])}'" if st else ""
            out += f"<tbody class='{cls}'{anchor}>{body}</tbody>"
        bodies.append(out)
        rest_part = part[t.end():] if t else ""
        if _txt(rest_part):
            rest.append(rest_part)
    if not bodies:
        return content
    thead = "<thead><tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr></thead>"
    table = f"<div class='tw' style='overflow:visible'><table class='alx'>{thead}{''.join(bodies)}</table></div>"
    return pre + table + "".join(rest)


def hero(title, name, md, rel, gate, project=None, mtime=None, live=None):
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
    stats = summary(name, md, live)
    glance = ("<div class='twrap glance'><table><thead><tr>"
              + "".join(f"<th title='{html.escape(h, quote=True)}'>{html.escape(k)}</th>" for k, _, h, _ in stats)
              + "</tr></thead><tbody><tr>"
              + "".join(f"<td class='{'warn' if w else ''}'>{v}" + (f"<small>{html.escape(h)}</small>" if h else "")
                        + "</td>" for _, v, h, w in stats)
              + "</tr></tbody></table></div>")
    return (f"<div class='cover'><h1>{html.escape(first.group(1) if first else title)}</h1>"
            f"<div class='l1'>{html.escape(l1)}</div>"
            f"<div class='l2'>{'  |  '.join(html.escape(m) for m in meta)}</div>"
            f"<div class='acts'><a href='/raw?name={name}' download>Download .md</a>"
            f"<a href='javascript:window.print()'>Print / PDF</a></div></div>" + glance)
