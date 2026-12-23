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
  font-family:Arial,"Liberation Sans",Helvetica,sans-serif;color:#222;font-size:14.5px;line-height:1.55}
.cover{text-align:center;padding:26px 0 30px;margin-bottom:26px;border-bottom:1px solid #e3e7ee}
.cover h1{font-size:34px;line-height:1.2;margin:0 0 12px;color:#1f4e89;font-weight:700;letter-spacing:0}
.cover .l1{font-size:16.5px;color:#333}.cover .l2{font-size:13px;color:#555;margin-top:6px}
.cover .acts{margin-top:16px;display:flex;gap:8px;justify-content:center}
.cover .acts a{font-size:12.5px;color:#1f4e89;border:1px solid #c5d3e8;border-radius:4px;padding:5px 12px;text-decoration:none}
.cover .acts a:hover{background:#f3f6fb}
.glance{margin:0 0 24px}.glance td{text-align:center;font-size:20px;font-weight:700;color:#1f4e89}
.glance td.warn{color:#b45309}.glance th{text-align:center}
.sheet .prose{font-size:14.5px;color:#222}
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
.sheet .prose p,.sheet .prose li{line-height:1.55}
.sheet tr:last-child td{border-bottom:1px solid #c5cdd8}
.sheet table{border-collapse:collapse;width:100%;font-size:13px;border:1px solid #c5cdd8;border-radius:0}
.sheet th{position:static;background:#1f4e89;color:#fff;text-transform:none;letter-spacing:0;font-size:13px;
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
        rows = sum(_table_rows(b) for _, b in secs)
        return [("Sections", len(secs), "", False), ("AL IDs", len(ids), "", False),
                ("Table rows", rows, "", False), ("Spec decisions", len(qs), "Qn cited", False),
                ("Pending / TBD", tbd, "", tbd > 0)]
    return [("Sections", len(secs), "", False), ("Questions cited", len(qs), "", False),
            ("Pending / TBD", tbd, "", tbd > 0)]


def _decorate_text(t, qinfo, in_td):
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
            parts[i] = _decorate_text(p, qinfo, in_td)
    return "".join(parts)


def sectioned(content):
    """The body in document form: the title goes (it is on the cover), tables scroll, assumptions boxed."""
    content = re.sub(r"<h2[^>]*>.*?</h2>", "", content, count=1, flags=re.S)
    content = re.sub(r"<blockquote>(\s*<p>)?\s*(Assumption)", r"<blockquote class='assume'>\1\2", content)
    return f"<div class='prose'>{content}</div>"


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
