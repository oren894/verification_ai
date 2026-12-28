"""Review dashboard: progress, spec, AL/VP, reviews, and the human actions.

    vmanager.py web [--host 127.0.0.1] [--port 8765]

Standard library only. It reads the same state the manager writes and calls the
same commands as the CLI (approve, reject, answer, resolve, rule-change, rules
confirm), so the browser and the terminal are interchangeable. It binds to
localhost by default: reach it through your VNC session or an SSH tunnel.
The look comes from theme.py, shared with the agents view and the project site.
"""

import html
import json
import os
import re
import secrets
import sys
import types
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pipeline
from config import Project
from state import State
from theme import STATUS, THEME_CSS, chip
import plain
import webauth

TOKEN = secrets.token_hex(16)
SHARED = False  # set by serve() when the dashboard is shared: shows Sign out
CSS = THEME_CSS + r"""
.card.plain{background:linear-gradient(135deg,#f5f9ff,#fbf7ff);border:1px solid #dbe5f5}
.pl-row{display:grid;grid-template-columns:30px 118px 1fr;gap:6px 10px;align-items:baseline;padding:7px 0;
  border-top:1px dashed #e2e8f0;font-size:16px;line-height:1.55}
.pl-row:first-of-type{border-top:0}.pl-i{font-size:19px}.pl-row b{color:#1e3a8a}
@media (max-width:700px){.pl-row{grid-template-columns:30px 1fr}.pl-row>span:last-child{grid-column:2}}
.qtabs{display:flex;gap:10px;flex-wrap:wrap;margin:6px 0 4px}
.qtabs .t{flex:1;min-width:200px;border-radius:12px;padding:12px 16px;font-weight:650;font-size:15.5px;text-decoration:none;
  display:flex;justify-content:space-between;align-items:center;border:1px solid}
.qtabs .t b{font-size:22px}
.qtabs .red{background:#fef2f2;color:#b91c1c;border-color:#fecaca}
.qtabs .violet{background:#f5f3ff;color:#6d28d9;border-color:#ddd6fe}
.qtabs .green{background:#ecfdf5;color:#047857;border-color:#a7f3d0}
.card.qa{border-left:5px solid #94a3b8}.card.qa.team{border-left-color:#8b5cf6}.card.qa.done{border-left-color:#10b981}
.card.qa.wait{border-left-color:#ef4444}
.card.alert[dir]{border-left:5px solid #ef4444}
.qq{font-size:18px;line-height:1.45;margin:6px 0 10px;color:#0f172a}div.qq{font-size:15.5px;margin:4px 0 8px}
.ans{background:#f0fdf4;border:1px solid #bbf7d0;border-radius:10px;padding:10px 14px;font-size:16px;margin:8px 0}
.ans span{display:block;font-size:12.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#047857;margin-bottom:2px}
.ans.team{background:#f5f3ff;border-color:#ddd6fe}.ans.team span{color:#6d28d9}
details.chg{margin-top:8px}details.chg summary{cursor:pointer;color:#6d28d9;font-weight:600}
label.opt{font-size:15.5px;line-height:1.5}
.hsteps{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:10px}
.hstep{display:flex;gap:12px;align-items:flex-start;background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:12px 14px}
.hstep .n{flex:none;width:32px;height:32px;border-radius:50%;display:grid;place-items:center;font-weight:750;
  background:#e2e8f0;color:#334155}
.hstep.done .n{background:#10b981;color:#fff}.hstep.in_progress .n{background:#3b82f6;color:#fff}
.hstep b{display:block;font-size:16px}.hstep span{color:#56657a;font-size:15px}
.gloss{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:4px 26px;margin:0}
.gl-row{display:grid;grid-template-columns:130px 1fr;gap:10px;padding:8px 0;border-bottom:1px solid #f1f5f9}
.gl-row dt{font-weight:700;color:#1e3a8a}.gl-row dd{margin:0;color:#334155;font-size:15px}
"""

STAGE_LABEL = {"spec": "Read the spec", "al": "Rules (AL)", "vp": "Test plan (VP)", "env_skeleton": "Bench frame",
               "uvm_agents": "Interfaces", "refmodel": "Ref model", "sequences": "Test inputs",
               "coverage": "Coverage", "sva": "Assertions", "env_integrate": "Put together",
               "debug": "Run & fix", "closure": "Finish"}


# ---------------------------------------------------------------------------
# Markdown: headings (with anchors + TOC), tables, lists, quotes, code, inline.
# ---------------------------------------------------------------------------
SRC_TAG = re.compile(r"\[(src|ans|assumed):\s*([^\]]+)\]")


def _inline(text):
    t = html.escape(text)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])", r"<i>\1</i>", t)
    t = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r"<a href='\2'>\1</a>", t)
    t = SRC_TAG.sub(lambda m: f"<span class='src {m.group(1)[0]}'>{m.group(1)} · {m.group(2)}</span>", t)
    t = re.sub(r"\bOPEN \((Q\d+)\)", r"<span class='chip red'>open \1</span>", t)
    return t


def _cell(text, header=""):
    """Table cells: AL IDs, V/X status and known status words become chips."""
    raw = text.strip()
    h = header.lower()
    if re.fullmatch(r"[A-Z]{3}-\d{2,3}", raw.strip("`* ")):
        return f"<span class='id'>{html.escape(raw.strip('`* '))}</span>"
    if h.startswith(("implemented", "checked")) or raw in ("V", "X", "W", "✓", "✗"):
        if raw.upper() in ("V", "✓", "YES"):
            return chip("✓ yes", "green")
        if raw.upper() in ("X", "✗", "NO"):
            return chip("✗ not yet", "gray")
        if raw.upper() == "W":
            return chip("waived", "violet")
    if "priority" in h and raw.lower() in ("high", "medium", "low"):
        return chip(raw, {"high": "red", "medium": "amber", "low": "gray"}[raw.lower()])
    if h.startswith(("status", "severity", "verdict", "result")) and raw.lower() in STATUS:
        return chip(raw)
    return _inline(raw)


WIDE_HEADERS = ("attribute", "description", "notes", "scenario", "question", "behaviour",
                "behavior", "check", "stimulus", "summary", "text", "why", "issue")


def _wide(text, header):
    """Long-text columns get a minimum width so words don't stack one per line."""
    t = text.strip()
    return len(t) > 40 or (len(t) > 12 and any(w in header.lower() for w in WIDE_HEADERS))


def _slug(text, used):
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"
    slug, n = base, 2
    while slug in used:
        slug, n = f"{base}-{n}", n + 1
    used.add(slug)
    return slug


def markdown(md, anchors=False, toc=None):
    """HTML from markdown. `toc` (a list) collects (level, text, id) for h1-h3."""
    out, lines, i, used = [], md.splitlines(), 0, set()
    anchors = anchors or toc is not None
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            lang = line[3:].strip().lower()
            block = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            drawn = None
            if lang == "diagram":
                try:
                    import diagram
                    drawn = diagram.figure("\n".join(block))
                except Exception:  # a broken block is shown as text, never breaks the page
                    drawn = None
            out.append(drawn or "<pre>" + html.escape("\n".join(block)) + "</pre>")
        elif re.match(r"#{1,6} ", line):
            level = len(line.split(" ")[0])
            text = line[level + 1:].strip()
            slug = _slug(text, used) if anchors else None
            ident = f' id="{slug}"' if slug else ""
            if toc is not None and level <= 3:
                toc.append((level, text, slug))
            out.append(f"<h{level + 1}{ident}>{_inline(text)}</h{level + 1}>")
        elif line.lstrip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    rows.append(cells)
                i += 1
            i -= 1
            if rows:
                header = rows[0]
                head = "".join(f"<th>{_inline(c)}</th>" for c in header)
                body = "".join(("<tr class='cont'>" if r and not r[0].strip() else "<tr>") + "".join(
                    f"<td{' class=wide' if _wide(c, header[j] if j < len(header) else '') else ''}>"
                    f"{_cell(c, header[j] if j < len(header) else '')}</td>"
                    for j, c in enumerate(r)) + "</tr>" for r in rows[1:])
                out.append(f"<div class='tw'><table><thead><tr>{head}</tr></thead>"
                           f"<tbody>{body}</tbody></table></div>")
        elif re.match(r"\s*([-*]|\d+\.) ", line):
            items = []
            while i < len(lines) and (re.match(r"\s*([-*]|\d+\.) ", lines[i])
                                      or (items and lines[i].startswith((" ", "\t")) and lines[i].strip())):
                if re.match(r"\s*([-*]|\d+\.) ", lines[i]):
                    items.append(re.sub(r"\s*([-*]|\d+\.) ", "", lines[i], count=1))
                else:                     # a wrapped line of the item above
                    items[-1] += " " + lines[i].strip()
                i += 1
            i -= 1
            out.append("<ul>" + "".join(f"<li>{_inline(x)}</li>" for x in items) + "</ul>")
        elif line.startswith(">"):
            block = []
            while i < len(lines) and lines[i].startswith(">"):
                block.append(lines[i].lstrip("> "))
                i += 1
            i -= 1
            out.append("<blockquote>" + "<br>".join(_inline(b) for b in block) + "</blockquote>")
        elif re.fullmatch(r"\s*(-{3,}|\*{3,})\s*", line):
            out.append("<hr>")
        elif line.strip():
            para = [line.strip()]        # wrapped lines of one paragraph go together
            while (i + 1 < len(lines) and lines[i + 1].strip()
                   and not re.match(r"(```|#{1,6} |\s*\||\s*([-*]|\d+\.) |>|\s*(-{3,}|\*{3,})\s*$)", lines[i + 1])):
                i += 1
                para.append(lines[i].strip())
            out.append(f"<p>{_inline(' '.join(para))}</p>")
        i += 1
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Shell
# ---------------------------------------------------------------------------
NAV = [
    ("Overview", [("/", "Progress"), ("/coverage", "Coverage"), ("/questions", "Questions"),
                  ("/agents", "Agents"), ("/help", "Help & words")]),
    ("Documents", [("/doc?name=spec", "Verification spec"), ("/doc?name=al", "Attribute list"),
                   ("/doc?name=vp", "Verification plan"),
                   ("/doc?name=spec_decisions_trace", "Decisions in the AL"),
                   ("/doc?name=decisions", "Decisions")]),
    ("Review", [("/reviews", "Reviews"), ("/bugs", "Bugs & spec decisions"), ("/supervision", "Supervisor")]),
    ("Setup", [("/rules", "Rules"), ("/runs", "Agent runs")]),
]
LIVE_NAV = tuple(item for _g, items in NAV for item in items)  # kept for callers


def _waiting_count(project, state):
    n = len(state.blockers())
    open_q = sum(1 for q in state.d["questions"] if q["answer"] is None and not q["blocking"])
    if state.d.get("rules_confirmed") != project.rules_fingerprint():
        n += 1
    n += sum(1 for b in state.d.get("bugs", []) if b["status"] == "suspected" and not b.get("blocking"))
    return n, open_q


def _to_confirm(state):
    """Answers the team gave itself that you have not looked at yet."""
    return sum(1 for q in state.d.get("questions", [])
               if q.get("self_answered") and q.get("answer") is not None and not q.get("confirmed"))


def _bugs_waiting(state):
    return sum(1 for b in state.d.get("bugs", []) if b["status"] == "suspected")


def _side(active, project=None, state=None, nav=None, static=False):
    if project is not None:
        brand = (f"<div class='brand'><div class='logo'>{html.escape(project.block[:3].upper())}</div>"
                 f"<div><b>{html.escape(project.block.upper())} verification</b>"
                 f"<span>{html.escape(project.cfg.get('project_name') or '')}</span></div></div>")
    else:
        brand = "<div class='brand'><div class='logo'>VAI</div><div><b>verification_ai</b></div></div>"
    counts = {}
    if project is not None and state is None:
        try:  # every page shows the waiting counts, also pages built without the state
            state = State(project)
        except Exception:
            state = None
    if project is not None and state is not None:
        n, q = _waiting_count(project, state)
        nb = _bugs_waiting(state)
        counts = {"/": n, "#progress": n, "/questions": q + _to_confirm(state), "#questions": q,
                  "/bugs": nb, "#bugs": nb}
    out = brand
    for group, items in (nav or NAV):
        out += f"<div class='navg'>{group}</div>"
        for href, label in items:
            on = " class='on'" if href == active else ""
            n = counts.get(href)
            badge = f"<span class='n'>{n}</span>" if n else ""
            hint = plain.NAV_HINT.get(href, "")
            tip = f" title='{html.escape(hint, quote=True)}'" if hint else ""
            out += f"<a href='{href}'{on}{tip}><i></i>{html.escape(label)}{badge}</a>"
    site = "site/index.html" if static else "/site/index.html"
    out += (f"<div class='navg'>Share</div><a href='{site}'><i></i>Project site</a>"
            f"<a href='{'site/agents.html' if static else '/site/agents.html'}'><i></i>Live agents page</a>")
    if SHARED and not static:
        out += "<div class='navg'>Session</div><a href='/logout'><i></i>Sign out</a>"
    if static:
        out += ("<div class='foot'>Read-only page, refreshed automatically. To act from the browser: "
                "<code>vmanager.py web</code></div>")
    return f"<nav class='side'>{out}</nav>"


LIVE_S = 5  # dashboard pages update themselves in place this often (seconds); 0 = off

LIVE_JS = """
(function(){
  var b=document.body, iv=parseInt(b.dataset.live||'0',10); if(!iv)return;
  var dirty=false, busy=false;
  function mark(e){if(e.target.closest&&e.target.closest('main'))dirty=true;}
  document.addEventListener('input',mark,true);document.addEventListener('change',mark,true);
  document.addEventListener('submit',function(){dirty=true;},true);
  function typing(){
    if(dirty)return true;
    var a=document.activeElement;
    if(a&&/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName))return true;
    var f=document.querySelectorAll('main input[type=text],main input[type=password],main textarea');
    for(var i=0;i<f.length;i++){if(f[i].value)return true;}
    return false;
  }
  function swap(d){
    if(!d||d.ver===b.dataset.ver||typing())return;
    var main=document.querySelector('main.main'), side=document.querySelector('nav.side');
    var open=[].map.call(main.querySelectorAll('details'),function(x){return x.open;});
    main.innerHTML=d.main; if(side&&d.side)side.outerHTML=d.side;
    [].forEach.call(main.querySelectorAll('details'),function(x,i){if(open[i])x.open=true;});
    [].forEach.call(main.querySelectorAll('script'),function(old){
      var s=document.createElement('script');s.textContent=old.textContent;old.parentNode.replaceChild(s,old);});
    b.dataset.ver=d.ver; if(d.title)document.title=d.title;
  }
  function tick(){
    if(busy||document.hidden||typing())return; busy=true;
    var done=function(){busy=false;};
    if(b.dataset.liveJs){
      var sc=document.createElement('script');sc.src=b.dataset.liveJs+'?t='+Date.now();
      sc.onload=function(){swap(window.VAI_DASH);sc.remove();done();};
      sc.onerror=function(){sc.remove();done();};document.head.appendChild(sc);
    }else if(location.protocol!=='file:'){
      fetch(location.href,{cache:'no-store',credentials:'same-origin',redirect:'manual'}).then(function(r){
        if(!r.ok)throw r;return r.text();}).then(function(t){
        var doc=new DOMParser().parseFromString(t,'text/html');
        var m=doc.querySelector('main.main'),sd=doc.querySelector('nav.side');
        if(m)swap({ver:doc.body.dataset.ver,main:m.innerHTML,side:sd?sd.outerHTML:'',title:doc.title});
      }).then(done,done);
    }else{done();}
  }
  setInterval(tick,iv*1000);
  document.addEventListener('visibilitychange',function(){if(!document.hidden)tick();});
})();
"""


def _ver(*parts):
    import hashlib
    return hashlib.sha1("\x00".join(parts).encode()).hexdigest()[:16]


def page(title, body, nav_items=None, refresh=None, active=None, project=None, state=None,
         live=None, live_js=None):
    """A full page. It updates itself in place every `live` seconds (no reload, so no white
    flash, no jump): from the server, or from `live_js` (a data file) for the static page.
    `refresh` is the static page's interval."""
    if nav_items is not None and nav_items is not LIVE_NAV:
        nav = [("Sections", list(nav_items))]
        side = _side(active, project, state, nav, static=True)
    else:
        side = _side(active, project, state)
    live = refresh if refresh else (LIVE_S if live is None else live)
    attrs = f" data-live='{int(live)}' data-ver='{_ver(side, body)}'" if live else ""
    attrs += f" data-live-js='{html.escape(live_js)}'" if live_js else ""
    return (f"<!doctype html><html><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body{attrs}>"
            f"<div class='shell'>{side}<main class='main'>{body}</main></div>"
            + f"<script>{NEED_JS}</script>"
            + (f"<script>{LIVE_JS}</script>" if live else "") + "</body></html>")


def _main(full_page):
    return full_page.split("<main class='main'>", 1)[1].rsplit("</main>", 1)[0]


def header(title, sub="", crumb="", right=""):
    return (f"<div class='ph'><div>{f'<div class=crumb>{crumb}</div>' if crumb else ''}"
            f"<h1>{html.escape(title)}</h1>{f'<div class=sub>{sub}</div>' if sub else ''}</div>"
            f"{right}</div>")


def empty(title, text):
    return f"<div class='card'><div class='empty'><b>{html.escape(title)}</b>{text}</div></div>"


# Forms that need something filled in: stopped in the browser with a short note (the card stays),
# and checked again on the server (EMPTY_NOTE).
NEED_JS = r"""
document.addEventListener('submit', function (ev) {
  var f = ev.target, a = f.getAttribute('action') || '';
  var v = f.querySelector('input[name=verdict]');
  var msg = {'/answer': 'Pick an option or write an answer first.',
             '/resolve': 'Pick an option or write your decision first.',
             '/reject': 'Write what to change first.'}[a];
  if (a === '/rule-change' && v && v.value === 'rejected') msg = 'Write why not first (it is sent to the agent).';
  if (!msg) return;
  var ok = !!f.querySelector('input[type=radio]:checked');
  f.querySelectorAll('textarea, input[type=text]').forEach(function (t) { if (t.value.trim()) ok = true; });
  if (ok) return;
  ev.preventDefault();
  var n = f.querySelector('.need-note');
  if (!n) { n = document.createElement('div'); n.className = 'need-note';
            n.style.cssText = 'color:#b91c1c;font-size:13px;margin-top:6px;font-weight:600'; f.appendChild(n); }
  n.textContent = msg;
}, true);
"""

EMPTY_NOTE = {"answer": "Pick an option or write an answer first.",
              "resolve": "Pick an option or write your decision first.",
              "reject": "Write what to change first.",
              "rule-change": "Write why not first (it is sent to the agent)."}


def empty_form(action, fields):
    """The note to show when a form that needs content came empty, else None."""
    if action in ("answer", "resolve"):
        filled = fields.get("text", "").strip() or fields.get("choice", "").strip()
    elif action == "reject":
        filled = fields.get("comments", "").strip()
    elif action == "rule-change" and fields.get("verdict") == "rejected":
        filled = fields.get("note", "").strip()
    else:
        return None
    return None if filled else EMPTY_NOTE[action]


def note_page(project, msg, status=400):
    return page("Not sent", header("Nothing was sent", "", "Overview")
                + f"<div class='card warn'><p><b>{html.escape(msg)}</b></p><p class='muted small'>"
                  "Nothing changed.</p><a class='btn' href='javascript:history.back()'>← Back to the card</a></div>",
                active="/", project=project)


def form(action, fields, button, secondary=False, danger=False):
    inner = f'<input type="hidden" name="token" value="{TOKEN}">'
    for name, kind, label in fields:
        if kind == "hidden":
            inner += f'<input type="hidden" name="{name}" value="{html.escape(label)}">'
        elif kind == "textarea":
            inner += (f'<label class="f">{label}</label>'
                      f'<textarea name="{name}" rows="3" required></textarea>')
        else:
            inner += f'<label class="f">{label}</label><input type="text" name="{name}">'
    cls = ' class="secondary"' if secondary else ' class="danger"' if danger else ""
    return f'<form method="post" action="{action}">{inner}<button{cls}>{button}</button></form>'


# ---------------------------------------------------------------------------
# The runner (run / run --wait / a queued grid job)
# ---------------------------------------------------------------------------
def runner_card(project, static=False, acted=False):
    """Who runs the pipeline now: running (agent, since), waiting (for what, since), queued, or
    none. Without a live runner the interactive page offers `submit --wait`, never silently."""
    import runlock
    lock, live, why = runlock.status(project)
    if lock and live:
        st = lock.get("state", "running")
        if st == "waiting":
            what = ", ".join(lock.get("waiting_for") or []) or "you"
            line = (f"<b>Waiting</b> for {_inline(what)} since {html.escape(lock.get('since', ''))}. "
                    "It goes on by itself once that is settled; no agent runs meanwhile.")
            color = "amber"
        elif st == "queued":
            line = f"<b>Queued</b> in the grid since {html.escape(lock.get('since', ''))}."
            color = "blue"
        else:
            agent = lock.get("agent")
            line = (f"<b>Running</b> {html.escape(agent)} <code>{html.escape(lock.get('agent_label') or '')}</code> "
                    f"since {html.escape(lock.get('agent_since') or '')}" if agent else
                    f"<b>Running</b> (between agents) since {html.escape(lock.get('since', ''))}") + "."
            color = "green"
        meta = (f"job {html.escape(str(lock.get('job_id') or '—'))} · host {html.escape(str(lock.get('host') or '—'))}"
                f" · pid {html.escape(str(lock.get('pid') or '—'))} · {html.escape(lock.get('mode') or 'run')}"
                + (f" · last check {html.escape(lock['checked'][11:])}" if lock.get("checked") else ""))
        return (f"<div class='card' style='box-shadow:inset 4px 0 0 #3b82f6'><div class='card-h'><h3>Runner</h3>"
                f"{chip(st, color)}</div><p style='margin:4px 0'>{line}</p>"
                f"<p class='muted small' style='margin:0'>{meta}</p></div>")
    gone = (f" The last one ({html.escape(runlock.describe(lock))}) is gone: {html.escape(why)}." if lock else "")
    button = ""
    if not static:
        button = ("<div class='actions'>" + form("/submit", [], "▶ Start run (submit --wait)") + "</div>"
                  "<p class='muted small' style='margin:6px 0 0'>Queues <code>vmanager.py run --wait</code> "
                  "as a grid job (qsub). Nothing starts unless you press it.</p>")
    text = ("Your decision is saved, but no runner is waiting to go on with it." if acted else
            "No runner: nothing runs and nothing waits." ) + gone
    return (f"<div class='card{' alert' if acted else ''}'><div class='card-h'><h3>Runner</h3>"
            f"{chip('none', 'red' if acted else 'slate')}</div><p style='margin:4px 0'>{text}</p>{button}</div>")


def submit_page(project, rc, msg):
    ok = rc == 0
    body = (header("Start run", "Queue the pipeline as a grid job.", "Overview")
            + f"<div class='card{'' if ok else ' alert'}'><p>"
            + (f"Submitted grid job <b>{html.escape(msg)}</b>: <code>vmanager.py run --wait</code>. "
               f"Log: <code>{html.escape(project.path('runspace', 'vai_run_job.out'))}</code>." if ok
               else html.escape(msg))
            + "</p><a class='btn' href='/'>Back to progress →</a></div>")
    return page("Start run", body, active="/", project=project)


# ---------------------------------------------------------------------------
# Progress
# ---------------------------------------------------------------------------
def _stepper(state):
    out = ""
    for n, sid in enumerate(pipeline.STAGE_IDS, 1):
        st = state.d["stages"].get(sid, {"status": "pending"})
        gate = state.d["gates"].get(sid)
        status = st["status"]
        cls = status + (" gate" if gate == "pending" else "")
        mark = "✓" if status == "done" and gate != "pending" else str(n)
        tip = html.escape(plain.STAGE_PLAIN.get(sid, ""), quote=True)
        if st.get("skipped"):
            detail = "skipped"
        elif gate == "pending":
            detail = "sign-off"
        elif "analysis_round" in st and status != "done":
            queued = len(st.get("gap_queue") or [])
            detail = f"round {st['analysis_round']}" + (f" · {queued} queued" if queued else "")
        elif "round" in st and status != "done":
            detail = f"review {st['round'] + 1}"
        elif "iteration" in st and status != "done":
            detail = f"iter. {st['iteration']}"
        elif sid == "closure" and st.get("coverage") is not None:
            detail = f"{st['coverage']}%"
        else:
            detail = {"done": "done", "pending": ""}.get(status, status.replace("_", " "))
        out += (f"<div class='step {cls}' title='{tip}'><div class='o'>{mark}</div>"
                f"<div class='l'>{STAGE_LABEL.get(sid, sid)}</div><div class='d'>{html.escape(detail)}</div></div>")
    return f"<div class='steps'>{out}</div>"


def progress_page(project, state, static=False, acted=False):
    stages = [state.d["stages"].get(s, {"status": "pending"}) for s in pipeline.STAGE_IDS]
    done = sum(1 for s in stages if s["status"] == "done")
    waits, open_q = _waiting_count(project, state)
    goal = project.rule("loops").get("coverage_goal_percent", 100)
    import covview
    cov_bad = covview.problem(project, state)
    cov = covview.percent(project, state)
    cov_card = (f"<div class='stat'><div class='k'>Functional coverage</div>"
                + (f"<div class='v'>{covview.pct(cov)}<small> / {goal}%</small></div>"
                   f"<div class='bar'><b style='width:{min(100, cov)}%'></b><em style='left:{min(100, goal)}%'></em></div>"
                   if cov is not None else "<div class='v'>—</div><div class='s'>no coverage run yet</div>")
                + ("<div class='s'><b style='color:#b91c1c'>The last coverage step failed</b></div>" if cov_bad else "")
                + f"<div class='s'><a href='{'#coverage' if static else '/coverage'}'>what is not covered →</a></div></div>")
    active = state.d.get("active")
    stats = (f"<div class='stats'>"
             f"<div class='stat'><div class='k'>Stages</div><div class='v'>{done}<small> / {len(stages)}</small></div>"
             f"<div class='bar'><b style='width:{100 * done // len(stages)}%'></b></div></div>"
             f"<div class='stat{' alert' if waits else ''}'><div class='k'>Waiting for you</div>"
             f"<div class='v'>{waits}</div><div class='s'>"
             + ("sign-offs, blocking questions, escalations" if waits else "nothing blocks the run")
             + (f" · {open_q} open question(s)" if open_q else "") + "</div></div>"
             + cov_card
             + f"<div class='stat'><div class='k'>Spend</div><div class='v'>${state.d['cost_usd']:.2f}</div>"
               f"<div class='s'>{state.d['runs']} agent runs</div></div></div>")
    now = ""
    if active:
        now = (f"<div class='card warn' style='box-shadow:inset 4px 0 0 #3b82f6'><b>Working now:</b> "
               f"{html.escape(active['role'])} — <code>{html.escape(active['label'])}</code> since "
               f"{active['since'][11:]} · <a href='{'site/agents.html' if static else '/agents'}'>see the team</a></div>")
    banner = (f"<div class='banner'><h1>{html.escape(project.block.upper())} verification</h1>"
              f"<div class='sub'>{html.escape(project.cfg.get('project_name') or '')} · "
              f"{html.escape(project.root)}</div><div class='tags'>"
              f"<span>{len(project.specs())} source document(s)</span>"
              f"<span>model {html.escape(project.rule('agents_runtime').get('model', ''))}</span>"
              f"<span>launcher {html.escape(project.rule('eda').get('launcher', ''))}</span>"
              f"<span>RTL {'hidden' if project.hidden_dirs() else 'visible'}</span></div></div>")
    body = (banner + plain_card(project, state) + stats + runner_card(project, static, acted) + now
            + f"<div class='card'><div class='card-h'><h3>Pipeline</h3>"
              f"<span class='muted small'>green = done · blue ring = working · red ring = waits for your sign-off</span></div>"
              f"{_stepper(state)}</div>"
            + f"<h2 class='sec'>Waiting for you {f'<span class=count>{waits}</span>' if waits else ''}</h2>"
            + waiting(project, state, static)
            + (f"<h2 class='sec'>Decided without you</h2><div class='card'>{auto_decisions_block(state)}"
               f"{_later_cards(state)}</div>" if any(not d.get('seen') for d in state.d.get('auto_decisions', []))
               or _later_cards(state) else ""))
    return page("Progress", body, active="/", project=project, state=state)


def plain_card(project, state):
    """What is going on, in four plain sentences."""
    try:
        rows = plain.now_summary(project, state, pipeline.STAGE_IDS, STAGE_LABEL)
    except Exception:
        return ""
    body = "".join(f"<div class='pl-row'><span class='pl-i'>{i}</span><b>{html.escape(k)}</b>"
                   f"<span>{html.escape(v)}</span></div>" for i, k, v in rows)
    return (f"<div class='card plain'><div class='card-h'><h3>In plain words</h3>"
            f"<a class='small' href='/help'>New here? How this works →</a></div>{body}</div>")


AD_KIND = {"question": "answered itself", "rule_change": "rule change kept for you",
           "review_limit": "review limit", "change_requests": "change requests left open",
           "dispute": "failure dispute"}


def auto_decisions_block(state, gate=None):
    """What the team decided without you since the last sign-off; approving marks it seen."""
    new = [d for d in state.d.get("auto_decisions", []) if not d.get("seen")]
    if not new:
        return ""
    rows = "".join(
        f"<tr><td><span class='id'>{html.escape(d['id'])}</span></td><td>{html.escape(str(d['stage']))}</td>"
        f"<td>{chip(AD_KIND.get(d['kind'], d['kind']), 'amber' if d['kind'] in ('review_limit', 'rule_change') else 'gray')}</td>"
        f"<td>{_inline(d['what'])}<br><span class='muted small'>{_inline(d['why'])}</span></td></tr>"
        for d in reversed(new))
    head = (f"<b>Decided without you since the last sign-off: {len(new)}</b>"
            + (" — approving this gate accepts them; to change one, answer its question again or "
               "decide its rule change below." if gate else ""))
    return (f"<details{' open' if len(new) <= 8 else ''} style='margin:10px 0'><summary>{head}</summary>"
            f"<table><tr><th>ID</th><th>Stage</th><th>Kind</th><th>What</th></tr>{rows}</table></details>")


def _later_cards(state):
    """Rule change requests kept for the next sign-off: decide any time, nothing waits on them."""
    rcs = [r for r in state.d["rule_changes"] if r["status"] == "pending" and r.get("deferred")]
    if not rcs:
        return ""
    return ("<p class='small' style='margin:12px 0 6px'><b>Rule changes kept for you</b> — the team goes on "
            "with the current rules; decide when you like.</p>"
            + "".join(rule_change_card(r) if r.get("clear") else
                      f"<div class='card'><b>{html.escape(r['id'])}</b> {_inline(r['proposed_change'])}"
                      f"<p class='muted small'>{_inline(r['reason'])}</p>"
                      + form("/rule-change", [("id", "hidden", r["id"]), ("verdict", "hidden", "applied"),
                                              ("note", "text", "Note")], "Mark applied")
                      + form("/rule-change", [("id", "hidden", r["id"]), ("verdict", "hidden", "rejected"),
                                              ("note", "text", "Why not")], "Reject", secondary=True) + "</div>"
                      for r in rcs))


def waiting(project, state, static=False):
    if static:
        items = state.blockers()
        if state.d.get("rules_confirmed") != project.rules_fingerprint():
            items.insert(0, "rules not confirmed: vmanager.py rules list / rules confirm")
        items += [f"{b['id']} suspected RTL bug: {b['title']}\n      decide with: vmanager.py bug {b['id']} "
                  f"confirm | reject \"why\"  (report {b.get('report', '')})"
                  for b in state.d.get("bugs", []) if b["status"] == "suspected" and not b.get("blocking")]
        if not items:
            return empty("Nothing waits for you", "The run can go on by itself.")
        return "".join(f"<div class='card alert'><pre style='background:#fff;color:#0f172a;border:0;padding:0;margin:0'>"
                       f"{html.escape(b)}</pre></div>" for b in items)
    cards = []
    if state.d.get("rules_confirmed") != project.rules_fingerprint():
        cards.append("<div class='card alert'><div class='card-h'><h3>Rules not confirmed</h3>"
                     f"{chip('waits for you', 'red')}</div><p class='muted'>The run will not start until you "
                     "confirm the rules and run conditions.</p><a class='btn' href='/rules'>Review the rules →</a></div>")
    for gate, status in state.d["gates"].items():
        if status == "pending":
            doc = {"spec": "/doc?name=spec", "al": "/doc?name=al",
                   "vp": "/doc?name=vp"}.get(gate, "/reviews")
            cards.append(
                f"<div class='card alert'><div class='card-h'><h3>Sign-off: {STAGE_LABEL.get(gate, gate)}</h3>"
                f"{chip('waits for you', 'red')}</div>"
                f"<p class='muted'>The stage is done and reviewed. <a href='{doc}'>Read it</a> · "
                f"<a href='/reviews#{gate}'>see its reviews</a></p>"
                + auto_decisions_block(state, gate)
                + "<div class='actions'>"
                + form("/approve", [("gate", "hidden", gate)], "✓ Approve")
                + form("/reject", [("gate", "hidden", gate),
                                   ("comments", "textarea", "What must change (sent to the author)")],
                       "Reject with comments", secondary=True) + "</div></div>")
    for q in state.d["questions"]:
        if q["answer"] is None:
            cards.append(question_card(q))
    for b in state.d.get("bugs", []):
        if b["status"] == "suspected":
            cards.append(bug_card(b, compact=True))
    for e in state.d["escalations"]:
        if e["status"] == "open" and e.get("clear"):
            cards.append(escalation_card(e))
        elif e["status"] == "open":
            cards.append(
                f"<div class='card alert'><div class='card-h'><h3>{e['id']} · escalation in "
                f"{html.escape(e['stage'])}</h3>{chip('escalated', 'red')}</div>"
                f"<p>{_inline(e['what'])}</p><details><summary>Details</summary>"
                f"<pre>{html.escape(json.dumps(e['details'], indent=2)[:6000])}</pre></details>"
                + form("/explain", [], "Explain this in plain words", secondary=True)
                + form("/resolve", [("id", "hidden", e["id"]), ("text", "textarea", "Your decision (sent to the author)")],
                       "Resolve") + "</div>")
    for rc in state.d["rule_changes"]:
        if rc.get("deferred"):
            continue          # kept for the sign-off: shown under "Decided without you"
        if rc["status"] == "pending" and rc.get("clear"):
            cards.append(rule_change_card(rc))
        elif rc["status"] == "pending":
            cards.append(
                f"<div class='card warn'><div class='card-h'><h3>{rc['id']} · rule change proposed</h3>"
                f"{chip(rc['rule_id'], 'violet')}</div>"
                f"<p>{_inline(rc['proposed_change'])}</p><p class='muted small'>By {rc['from_role']} — "
                f"{_inline(rc['reason'])}</p><p class='muted small'>If you agree, change the rule "
                f"(<a href='/rules'>Rules</a> or the CLI), then mark it applied.</p>"
                + form("/explain", [], "Explain this in plain words", secondary=True)
                + "<div class='actions'>"
                + form("/rule-change", [("id", "hidden", rc["id"]), ("verdict", "hidden", "applied"),
                                        ("note", "text", "Note")], "Mark applied")
                + form("/rule-change", [("id", "hidden", rc["id"]), ("verdict", "hidden", "rejected"),
                                        ("note", "text", "Why not")], "Reject", secondary=True)
                + "</div></div>")
    return "".join(cards) or empty("Nothing waits for you", "The run can go on by itself.")


BUG_CHIP = {"suspected": "red", "confirmed": "amber", "retest": "blue", "closed": "green",
            "rejected": "gray"}
BUG_TEXT = {"suspected": "suspected — waits for you", "confirmed": "confirmed · with the designer",
            "retest": "fixed · retest pending", "closed": "closed · retest passed",
            "rejected": "not a bug"}


def bug_card(b, compact=False, static=False):
    """One RTL bug: what goes wrong, how to reproduce, why it is not the environment, your decision."""
    kv = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in (
        ("Expected", _inline(b.get("expected") or "—")), ("Observed", _inline(b.get("observed") or "—")),
        ("Spec", _inline(b.get("spec_ref") or "—")),
        ("AL IDs", " ".join(f"<span class='id'>{html.escape(a)}</span>" for a in b.get("al_ids") or []) or "—"),
        ("First error", f"<code>{html.escape(b.get('first_error', ''))}</code>"),
        ("Failing runs", f"{len(b['runs'])}: " + ", ".join(html.escape(r) for r in b["runs"][:6])
         + (" …" if len(b["runs"]) > 6 else ""))))
    detail = (f"<details><summary>Reproduce, evidence and the independent check</summary>"
              f"<pre>{html.escape(b.get('repro') or '')}</pre>"
              f"<p><b>Why not the environment.</b> {_inline(b.get('why_not_env') or '—')}</p>"
              f"<p><b>Evidence.</b> {_inline(b.get('evidence') or '—')}</p>"
              f"<p><b>Reviewer (tried to prove it wrong).</b> {_inline(b.get('review') or '—')}</p>"
              + (f"<p><b>History.</b><br>{'<br>'.join(html.escape(h) for h in b['history'])}</p>"
                 if b.get("history") else "")
              + f"<p class='muted small'>Report for the designer: <code>{html.escape(b.get('report', ''))}</code></p>"
              "</details>")
    actions = ""
    if static:
        actions = (f"<p class='muted small'>Decide with <code>vmanager.py bug {b['id']} confirm</code> · "
                   f"<code>reject \"why\"</code> · <code>fixed</code></p>")
    elif b["status"] == "suspected":
        actions = ("<div class='actions'>"
                   + form("/bug", [("id", "hidden", b["id"]), ("action", "hidden", "confirm"),
                                   ("note", "text", "Note (optional)")], "✓ Real bug: send to the designer")
                   + form("/bug", [("id", "hidden", b["id"]), ("action", "hidden", "reject"),
                                   ("note", "textarea", "Why it is not an RTL bug (goes to the analyst)")],
                          "Not a bug", secondary=True) + "</div>")
    elif b["status"] == "confirmed":
        actions = ("<div class='actions'>" + form("/bug", [("id", "hidden", b["id"]), ("action", "hidden", "fixed"),
                                                           ("note", "text", "RTL version / note")],
                                                  "The designer fixed it: retest") + "</div>")
    cls = "card alert" if b["status"] == "suspected" else "card"
    return (f"<div class='{cls}' id='{b['id']}'><div class='card-h'><h3>{b['id']} · {_inline(b['title'])}</h3>"
            f"{chip(BUG_TEXT.get(b['status'], b['status']), BUG_CHIP.get(b['status'], 'gray'))}</div>"
            f"<dl class='kv'>{kv}</dl>{detail}{actions}</div>")


def _waiting_card(q):
    """A question that waits for you, on the read-only page."""
    c = q.get("clear") or {}
    return (f"<div class='card qa wait' dir='auto'><div class='card-h'><div><span class='id'>{q['id']}</span> "
            f"<b>{_inline(c.get('title') or '')}</b></div>{chip('waits for you', 'red')}</div>"
            f"<h3 class='qq'>{_inline(c.get('plain_question') or q['question'])}</h3>"
            f"<p class='muted small'>Answer it on the dashboard (<code>vmanager.py web</code>) or "
            f"<code>vmanager.py answer {q['id']} …</code></p></div>")


def bugs_page(state, project=None, static=False):
    import triageview
    bugs = state.d.get("bugs", [])
    current, earlier = triageview.groups(project, state) if project is not None else ([], [])
    body = header("Bugs & spec decisions", "Why tests fail: bugs in the design, places where the spec must be "
                  "decided first, and what is still being looked at. Every RTL bug was challenged by a skeptic "
                  "before it reached you; tests failing on a known bug do not stop the run.", "Review")
    cards = {"waiting": _waiting_card if static else question_card,
             "team": lambda q: _team_answer_card(q, static), "decided": _answered_card}
    decide = triageview.decisions_section(state, current + earlier, cards)
    if bugs:
        order = {"suspected": 0, "confirmed": 1, "retest": 2, "closed": 3, "rejected": 4}
        counts = {k: sum(1 for b in bugs if b["status"] == k) for k in order}
        stats = "".join(f"<div class='stat'><div class='k'>{k}</div><div class='v'>{counts[k]}</div></div>"
                        for k in ("suspected", "confirmed", "retest", "closed"))
        body += f"<div class='stats'>{stats}</div>"
    body += triageview.groups_section(current, earlier, BUG_TEXT) + decide
    body += f"<h2 class='sec'>RTL bugs <span class='count'>{len(bugs)}</span></h2>"
    body += "".join(bug_card(b, static=static)
                    for b in sorted(bugs, key=lambda b: (order.get(b["status"], 9), b["id"]))) if bugs else empty(
        "No RTL bugs", "Failing tests are analysed first; only claims that survive the reviewer appear here.")
    return page("Bugs & spec decisions", body, active="/bugs", project=project, state=state)


def _explained(c):
    """Background, quote, example, why, terms of an explained item."""
    out = ""
    if c.get("background"):
        out += f"<p style='margin:6px 0'>{_inline(c['background'])}</p>"
    if c.get("spec_quote"):
        out += (f"<blockquote style='margin:8px 0;padding:6px 12px;border-left:3px solid #94a3b8;"
                f"background:#f8fafc;color:#334155'>{_inline(c['spec_quote'])}</blockquote>")
    out += "<dl class='kv'>"
    for key, name in (("example", "Example"), ("why_it_matters", "Why it matters"),
                      ("maybe_answered_in_spec", "Maybe already in the spec")):
        if c.get(key):
            out += f"<dt>{name}</dt><dd style='font-family:inherit;font-size:13.5px'>{_inline(c[key])}</dd>"
    if c.get("terms"):
        out += ("<dt>Terms</dt><dd style='font-family:inherit;font-size:13.5px'>"
                + "<br>".join(f"<code>{html.escape(t['term'])}</code> — {_inline(t['meaning'])}" for t in c["terms"])
                + "</dd>")
    return out + "</dl>"


def _option_rows(c):
    rows = ""
    for i, o in enumerate(c.get("options") or [], 1):
        rec = chip("recommended", "blue") if c.get("recommended_option") == i else ""
        hi = " style='border-color:#3b82f6;background:#eff6ff'" if rec else ""
        rows += (f"<div class='opt'{hi}>"
                 f"<span><b>{i}. {_inline(o['text'])}</b><br><span class='small'>{_inline(o['meaning'])}</span>"
                 f"<br><span class='muted small'>For verification: {_inline(o['consequence'])}</span></span>"
                 f"<span class='rec'>{rec}</span></div>")
    if c.get("recommendation_reason"):
        rows += f"<p class='small' style='margin:6px 0'><b>Why this recommendation:</b> {_inline(c['recommendation_reason'])}</p>"
    return rows


def rule_change_card(rc):
    """A rule change request in plain words: what would change, what yes and no mean, what yes takes;
    a one-click Apply when it is exactly one setting."""
    c = rc["clear"]
    st = c.get("setting")
    head = (f"<div class='card warn' dir='auto'><div class='card-h'><div><span class='id'>{html.escape(rc['id'])}</span> "
            f"<b>{_inline(c.get('title') or 'Rule change')}</b> <span class='muted small'>asked by "
            f"{html.escape(rc['from_role'])} · rule {html.escape(rc['rule_id'])}</span></div>"
            f"{chip('decide', 'amber')}</div>"
            f"<h3 style='font-size:16.5px;margin:4px 0 8px'>{_inline(c.get('plain_question') or rc['proposed_change'])}</h3>")
    how = (f"<div class='card' style='margin:10px 0;background:#f8fafc'><b>What “yes” takes:</b> "
           f"{_inline(c.get('how_to_apply') or '—')}</div>")
    if st:
        yes = form("/rule-change", [("id", "hidden", rc["id"]), ("verdict", "hidden", "apply"),
                                    ("note", "text", "Note (optional)")],
                   f"✓ Yes: set {html.escape(st['rule_id'])}.{html.escape(st['key'])} = {html.escape(st['value'])}")
    else:
        yes = form("/rule-change", [("id", "hidden", rc["id"]), ("verdict", "hidden", "applied"),
                                    ("note", "text", "Note (optional)")], "✓ Yes, it is done")
    no = form("/rule-change", [("id", "hidden", rc["id"]), ("verdict", "hidden", "rejected"),
                               ("note", "text", "Why not (sent to the agent)")], "No, keep it as it is", secondary=True)
    orig = (f"<details style='margin-top:8px'><summary class='muted small'>Original request from "
            f"{html.escape(rc['from_role'])}</summary><dl class='kv'><dt>Change</dt><dd style='font-family:inherit'>"
            f"{_inline(rc['proposed_change'])}</dd><dt>Reason</dt><dd style='font-family:inherit'>"
            f"{_inline(rc['reason'])}</dd></dl></details>")
    return head + _explained(c) + _option_rows(c) + how + f"<div class='actions'>{yes}{no}</div>" + orig + "</div>"


def escalation_card(e):
    """An escalation in plain words: the decision needed, the options as ready-made decisions."""
    c = e["clear"]
    inner = (f'<input type="hidden" name="token" value="{TOKEN}">'
             f'<input type="hidden" name="id" value="{html.escape(e["id"])}">')
    for i, o in enumerate(c.get("options") or [], 1):
        checked = " checked" if c.get("recommended_option") == i else ""
        star = chip("recommended", "blue") if checked else ""
        inner += (f"<label class='opt'><input type='radio' name='choice' value='{i}'{checked}>"
                  f"<span><b>{_inline(o['text'])}</b><br><span class='small'>{_inline(o['meaning'])}</span>"
                  f"<br><span class='muted small'>For verification: {_inline(o['consequence'])}</span></span>"
                  f"<span class='rec'>{star}</span></label>")
    if c.get("recommendation_reason"):
        inner += f"<p class='small' style='margin:6px 0'><b>Why this recommendation:</b> {_inline(c['recommendation_reason'])}</p>"
    inner += ("<label class='f'>Your own decision, or detail to add (optional)</label>"
              "<textarea name='text' rows='2'></textarea>")
    return (f"<div class='card alert' dir='auto'><div class='card-h'><div><span class='id'>{html.escape(e['id'])}</span> "
            f"<b>{_inline(c.get('title') or 'Escalation')}</b> <span class='muted small'>stage "
            f"{html.escape(e['stage'])}</span></div>{chip('escalated', 'red')}</div>"
            f"<h3 style='font-size:16.5px;margin:4px 0 8px'>{_inline(c.get('plain_question') or e['what'])}</h3>"
            + _explained(c) + f'<form method="post" action="/resolve">{inner}<button>Decide {html.escape(e["id"])}</button></form>'
            f"<details style='margin-top:8px'><summary class='muted small'>Original escalation</summary>"
            f"<p>{_inline(e['what'])}</p><pre>{html.escape(json.dumps(e['details'], indent=2)[:6000])}</pre></details></div>")


def question_card(q):
    """A question in plain words (question_writer) with its context, the options explained, the
    recommendation preselected; the agent's original question folded under it."""
    sev = q.get("severity") or ("blocking" if q["blocking"] else "open")
    chips = chip(sev, STATUS.get(sev, "red" if q["blocking"] else "amber"))
    if q.get("category"):
        chips += " " + chip(q["category"], "slate")
    if q["blocking"]:
        chips += " " + chip("waits for you", "red")
    c = q.get("clear") or {}
    title = c.get("title")
    head = (f"<div class='card{' alert' if q['blocking'] else ' warn'}' dir='auto'><div class='card-h'>"
            f"<div><span class='id'>{html.escape(q['id'])}</span> "
            + (f"<b>{_inline(title)}</b> " if title else "")
            + f"<span class='muted small'>from {html.escape(q['from_role'])}</span></div><div>{chips}</div></div>"
            f"<h3 style='font-size:16.5px;margin:4px 0 8px'>{_inline(c.get('plain_question') or q['question'])}</h3>")
    ctx = ""
    if c:
        if c.get("background"):
            ctx += f"<p style='margin:6px 0'>{_inline(c['background'])}</p>"
        if c.get("spec_quote"):
            ctx += (f"<blockquote style='margin:8px 0;padding:6px 12px;border-left:3px solid #94a3b8;"
                    f"background:#f8fafc;color:#334155'>{_inline(c['spec_quote'])}</blockquote>")
        ctx += "<dl class='kv'>"
        if c.get("example"):
            ctx += f"<dt>Example</dt><dd style='font-family:inherit;font-size:13.5px'>{_inline(c['example'])}</dd>"
        if c.get("why_it_matters"):
            ctx += (f"<dt>Why it matters</dt><dd style='font-family:inherit;font-size:13.5px'>"
                    f"{_inline(c['why_it_matters'])}</dd>")
        if c.get("maybe_answered_in_spec"):
            ctx += (f"<dt>Maybe already in the spec</dt><dd style='font-family:inherit;font-size:13.5px'>"
                    f"{_inline(c['maybe_answered_in_spec'])}</dd>")
        if c.get("terms"):
            ctx += ("<dt>Terms</dt><dd style='font-family:inherit;font-size:13.5px'>"
                    + "<br>".join(f"<code>{html.escape(t['term'])}</code> — {_inline(t['meaning'])}" for t in c["terms"])
                    + "</dd>")
        ctx += "</dl>"
    else:
        ctx += "<dl class='kv'>"
        ctx += f"<dt>Where</dt><dd>{_inline(q.get('where') or q['spec_ref'])}</dd>"
        if q.get("issue"):
            ctx += f"<dt>The gap</dt><dd style='font-family:inherit;font-size:13.5px'>{_inline(q['issue'])}</dd>"
        if q.get("why"):
            ctx += f"<dt>Why it matters</dt><dd style='font-family:inherit;font-size:13.5px'>{_inline(q['why'])}</dd>"
        ctx += "</dl>"
    options = q.get("options") or []
    explained = c.get("options") or []
    inner = (f'<input type="hidden" name="token" value="{TOKEN}">'
             f'<input type="hidden" name="id" value="{html.escape(q["id"])}">')
    rec = q.get("recommended", "")

    def matches(i, o):
        if c.get("recommended_option"):
            return c["recommended_option"] == i
        return rec and (o == rec or rec.startswith(o) or o in rec)

    if options:
        any_rec = False
        for i, o in enumerate(options, 1):
            checked = " checked" if matches(i, o) and not any_rec else ""
            any_rec = any_rec or bool(checked)
            star = chip("recommended", "blue") if checked else ""
            e = explained[i - 1] if i - 1 < len(explained) else None
            text = (f"<span><b>{_inline(e['text'])}</b><br><span class='small'>{_inline(e['meaning'])}</span>"
                    f"<br><span class='muted small'>For verification: {_inline(e['consequence'])}</span></span>"
                    if e else f"<span>{_inline(o)}</span>")
            inner += (f"<label class='opt'><input type='radio' name='choice' value='{i}'{checked}>"
                      f"{text}<span class='rec'>{star}</span></label>")
        if rec and not any_rec:
            inner += (f"<label class='opt'><input type='radio' name='choice' value='recommended' checked>"
                      f"<span>{_inline(rec)}</span><span class='rec'>{chip('recommended', 'blue')}</span></label>")
        if c.get("recommendation_reason"):
            inner += f"<p class='small' style='margin:6px 0'><b>Why this recommendation:</b> {_inline(c['recommendation_reason'])}</p>"
        inner += ("<label class='f'>Your own answer, or detail to add (optional)</label>"
                  "<textarea name='text' rows='2'></textarea>")
    else:
        if q.get("assumption"):
            ctx += f"<p class='muted small'>Working assumption meanwhile: {_inline(q['assumption'])}</p>"
        inner += "<label class='f'>Answer</label><textarea name='text' rows='3' required></textarea>"
    orig = "" if c else form("/explain", [], "Explain this in plain words", secondary=True)
    if c:
        orig = (f"<details style='margin-top:8px'><summary class='muted small'>Original question from "
                f"{html.escape(q['from_role'])}</summary><dl class='kv'>"
                f"<dt>Question</dt><dd style='font-family:inherit'>{_inline(q['question'])}</dd>"
                f"<dt>Where</dt><dd>{_inline(q.get('where') or q.get('spec_ref') or '')}</dd>"
                + (f"<dt>The gap</dt><dd style='font-family:inherit'>{_inline(q['issue'])}</dd>" if q.get("issue") else "")
                + "</dl></details>")
    return (head + ctx + f'<form method="post" action="/answer">{inner}<button>Answer {html.escape(q["id"])}</button></form>'
            + orig + "</div>")


def _team_answer_card(q, static=False):
    """An answer the team gave itself: what it chose and why; keep it or change it."""
    c = q.get("clear") or {}
    title = c.get("title") or ""
    form_ = ""
    if not static:
        opts = q.get("options") or []
        radios = "".join(f"<label class='opt'><input type='radio' name='choice' value='{i}'"
                         f"{' checked' if o == q['answer'] or str(q['answer']).startswith(o) else ''}>"
                         f"<span>{_inline(o)}</span></label>" for i, o in enumerate(opts, 1))
        form_ = (f"<div class='actions'>"
                 + form("/answer", [("id", "hidden", q["id"]), ("text", "hidden", q["answer"])],
                        "✓ Keep the team's answer")
                 + "</div>"
                 + (f"<details class='chg'><summary>Change it</summary><form method='post' action='/answer'>"
                    f"<input type='hidden' name='token' value='{TOKEN}'><input type='hidden' name='id' value='{html.escape(q['id'])}'>"
                    f"{radios}<label class='f'>Or write your own answer</label><textarea name='text' rows='2'></textarea>"
                    f"<button>Save my answer</button><p class='muted small'>The documents that used the old answer "
                    f"are reopened and fixed automatically.</p></form></details>"))
    return (f"<div class='card qa team' dir='auto'><div class='card-h'><div><span class='id'>{html.escape(q['id'])}</span> "
            f"<b>{_inline(title)}</b></div>{chip('the team decided · please check', 'violet')}</div>"
            f"<h3 class='qq'>{_inline(c.get('plain_question') or q['question'])}</h3>"
            + (f"<p class='muted'>{_inline(c['background'])}</p>" if c.get("background") else "")
            + f"<div class='ans team'><span>The team chose</span>{_inline(str(q['answer']))}</div>"
            + (f"<p class='small'><b>Why:</b> {_inline(c['recommendation_reason'])}</p>"
               if c.get("recommendation_reason") else "")
            + form_ + "</div>")


def _answered_card(q):
    c = q.get("clear") or {}
    who = ("you" if q.get("answered_by") == "engineer" or not q.get("self_answered") else "the team")
    if q.get("confirmed"):
        who = "the team, confirmed by you"
    return (f"<div class='card qa done' dir='auto'><div class='card-h'><div><span class='id'>{html.escape(q['id'])}</span> "
            f"<b>{_inline(c.get('title') or '')}</b></div>{chip('answered', 'green')}</div>"
            f"<div class='qq small'>{_inline(c.get('plain_question') or q['question'])}</div>"
            f"<div class='ans'><span>Answer · by {html.escape(who)}</span>{_inline(str(q['answer']))}</div></div>")


def questions_page(project, state, static=False):
    qs = state.d.get("questions", [])
    wait = [q for q in qs if q.get("answer") is None]
    team = [q for q in qs if q.get("answer") is not None and q.get("self_answered") and not q.get("confirmed")]
    done = [q for q in qs if q.get("answer") is not None and q not in team]
    intro = ("<div class='card plain'><div class='pl-row'><span class='pl-i'>💡</span><b>What is this?</b>"
             "<span>When the spec does not say something clearly, an agent asks. Each question is rewritten in "
             "plain words, with the options and what each one means. Most of them the team answers by itself "
             "so the work never stops; you can check those answers and change any of them.</span></div></div>")
    tabs = (f"<div class='qtabs'><a href='#wait' class='t red'>Waiting for you <b>{len(wait)}</b></a>"
            f"<a href='#team' class='t violet'>The team decided — check <b>{len(team)}</b></a>"
            f"<a href='#done' class='t green'>Answered <b>{len(done)}</b></a></div>")

    def sec(sid, title, sub, cards, none):
        return (f"<h2 class='sec' id='{sid}'>{title} <span class=count>{len(cards)}</span></h2>"
                f"<p class='muted' style='margin:-6px 0 12px'>{sub}</p>"
                + ("".join(cards) if cards else empty(none, "")))
    if static:
        wait_cards = [_waiting_card(q) for q in wait]
    else:
        wait_cards = [question_card(q) for q in wait]
    body = (header("Questions", "What the spec left unclear, in plain words, and the answers.", "Overview")
            + intro + tabs
            + sec("wait", "Waiting for you", "The team needs your answer to go on with these.", wait_cards,
                  "Nothing waits for you")
            + sec("team", "The team decided — please check",
                  "The team answered these itself so the work could go on. Keep the answer or change it.",
                  [_team_answer_card(q, static) for q in team], "Nothing to check")
            + sec("done", "Answered", "Settled answers. They count like the spec itself.",
                  [_answered_card(q) for q in reversed(done)], "No answers yet"))
    return page("Questions", body, active="/questions", project=project, state=state)


def help_page(project, state):
    steps = "".join(
        f"<div class='hstep {state.d['stages'].get(s, {}).get('status', 'pending')}'><span class='n'>{i}</span>"
        f"<div><b>{html.escape(STAGE_LABEL.get(s, s))}</b><span>{html.escape(plain.STAGE_PLAIN.get(s, ''))}</span></div></div>"
        for i, s in enumerate(pipeline.STAGE_IDS, 1))
    body = (header("How this works", "In one minute, without the jargon.", "Help")
            + "<div class='card plain'><div class='pl-row'><span class='pl-i'>🎯</span><b>The goal</b><span>"
              "A team of AI agents builds a test bench that proves a hardware block does what its spec says. "
              "They write the documents, the code and the tests; you make the decisions.</span></div>"
              "<div class='pl-row'><span class='pl-i'>🙋</span><b>What you do</b><span>Three things only: "
              "<b>answer questions</b> the spec left open, <b>approve</b> the three main documents (the spec, "
              "the rules list and the test plan), and <b>decide</b> when the team is stuck. Everything waiting "
              "for you is on the Progress page, with a red number in the menu.</span></div>"
              "<div class='pl-row'><span class='pl-i'>🤖</span><b>What the team does alone</b><span>Everything "
              "else. When it has to guess, it writes down the guess and goes on; you see those guesses under "
              "“Decided without you” and can change any of them.</span></div></div>"
            + "<h2 class='sec'>The steps</h2><div class='hsteps'>" + steps + "</div>"
            + "<h2 class='sec'>Words you will see</h2><div class='card'>" + plain.glossary_html() + "</div>")
    return page("Help", body, active="/help", project=project, state=state)


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------
DOCS = {"spec": ("Verification spec", "Our closed spec: source documents + your answers. Binding for every agent."),
        "al": ("Attribute list", "Every behaviour verification must prove, with its implementation and check status."),
        "vp": ("Verification plan", "How each attribute is proven: stimulus, checker, coverage, test."),
        "spec_questions": ("Questions", "Holes and ambiguities the agents raised, with your answers."),
        "spec_decisions_trace": ("Decisions in the AL", "Every answered question, who decided it, and "
                                 "the AL IDs that check it."),
        "spec_answers": ("Answers", "Your answers, binding like the spec."),
        "decisions": ("Decisions", "Sign-offs, escalation decisions and rule changes.")}


def _doc_rich(project, name, title, active, path, text, content, toc):
    """VP / AL / spec: summary, section cards, chips, question hovers, scrollspy, print."""
    import docview
    qinfo, gate, rules, banner = {}, "", {}, ""
    try:
        st = State(project)
        gate = st.d.get("gates", {}).get(name, "")
        for q in st.d.get("questions", []):
            c = q.get("clear") or {}
            tip = (f"{q['id']}: {c.get('plain_question') or q['question']}\n→ "
                   f"{q['answer'] if q.get('answer') is not None else 'not answered yet'}"
                   + (" (decided by the team, not yet confirmed by you)" if q.get("self_answered") else ""))
            qinfo[q["id"]] = {"tip": tip, "self": bool(q.get("self_answered"))}
        if name == "al":
            import covview
            rules = covview.rule_status(project, st)
            banner = covview.al_banner(project, st, rules)
    except Exception:
        pass
    body_html = docview.sectioned(docview.decorate(content, qinfo))
    if name == "al":
        body_html = docview.al_table(body_html, rules)
    rows = content.count("<tr>")
    sel = ".sheet .alx tbody.att" if name == "al" else ".sheet tbody tr"
    ph = "Search the rules… (an ID like CNT-01, or any word)" if name == "al" else "Filter table rows… (ID, test, word)"
    filt = ("<div class='dfilter'><input type='text' placeholder='" + ph + "' "
            "oninput=\"var v=this.value.toLowerCase();document.querySelectorAll('" + sel + "').forEach("
            "function(r){if(r.closest('.glance'))return;r.style.display=r.textContent.toLowerCase().indexOf(v)<0?'none':''})\">"
            f"<span class='muted small'>{rows} rows</span></div>") if rows > 12 else ""
    if name == "al" and filt:
        filt = re.sub(r"<span class='muted small'>\d+ rows</span>", "", filt)
        filt = filt.replace("<div class='dfilter'>", "<div class='dfilter alf'>", 1)
    toc_html = "".join(f"<a class='l{lvl}' href='#{slug}'>{_inline(t)}</a>" for lvl, t, slug in toc if lvl in (2, 3))
    rel = os.path.relpath(path, project.root)
    sheet = (f"<div class='sheet{' al' if name == 'al' else ''}'>" + docview.hero(title, name, text, rel, gate, project, os.path.getmtime(path), rules)
             + body_html + "</div>")
    body = (f"<style>{docview.CSS}</style>"
            + (f"<div class='doc2'><aside class='toc'><b>Contents</b>{toc_html}</aside><div>{filt}{sheet}</div></div>"
               if toc_html and name != "al" else f"{banner}{filt}{sheet}")
            + f"<script>{docview.JS}</script>")
    return page(title, body, active=active, project=project)


def doc_page(project, name):
    paths = {"spec": project.derived_spec_file(), "al": project.al_file(), "vp": project.vp_file(),
             "spec_questions": project.path("docs", "spec_questions.md"),
             "spec_decisions_trace": project.path("docs", "spec_decisions_trace.md"),
             "spec_answers": project.path("docs", "spec_answers.md"),
             "decisions": project.path("docs", "decisions.md")}
    path = paths.get(name)
    title, sub = DOCS.get(name, (name, ""))
    active = f"/doc?name={name}"
    if not path or not os.path.exists(path):
        return page(title, header(title, sub, "Documents")
                    + empty(f"{title} not written yet", "It appears here as soon as its stage writes it."),
                    active=active, project=project)
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    toc = []
    content = markdown(text, toc=toc)
    if name in ("vp", "al", "spec"):
        return _doc_rich(project, name, title, active, path, text, content, toc)
    toc_html = "".join(f"<a class='l{lvl}' href='#{slug}'>{_inline(t)}</a>" for lvl, t, slug in toc if lvl > 1) \
        or "".join(f"<a href='#{slug}'>{_inline(t)}</a>" for lvl, t, slug in toc)
    rows = content.count("<tr>")
    filt = ("<div class='filter'><input type='text' placeholder='Filter rows… (ID, word, status)' "
            "oninput=\"var v=this.value.toLowerCase();document.querySelectorAll('.prose tbody tr').forEach("
            "function(r){r.style.display=r.textContent.toLowerCase().indexOf(v)<0?'none':''})\">"
            f"<span class='muted small'>{rows} rows</span></div>") if rows > 12 else ""
    rel = os.path.relpath(path, project.root)
    body = (header(title, f"{html.escape(sub)} <span class='mono'>{html.escape(rel)}</span>", "Documents")
            + (f"<div class='doc'><aside class='toc'><b>Contents</b>{toc_html}</aside>"
               f"<div class='card prose'>{filt}{content}</div></div>"
               if len(toc) >= 4 else f"<div class='card prose'>{filt}{content}</div>"))
    return page(title, body, active=active, project=project)


# ---------------------------------------------------------------------------
# Reviews, supervisor, rules, runs
# ---------------------------------------------------------------------------
def coverage_page(project, state):
    import covview
    body = header("Coverage", "How much of the plan the tests have exercised, and what is still not covered.",
                  "Overview") + covview.body(project, state)
    return page("Coverage", body, active="/coverage", project=project, state=state)


def reviews_page(state, project=None):
    body = header("Reviews", "Every review round: the reviewers' notes and how the author answered each one.",
                  "Review")
    any_ = False
    for sid in pipeline.STAGE_IDS:
        st = state.d["stages"].get(sid, {})
        hist = st.get("history", [])
        if not hist:
            continue
        any_ = True
        body += (f"<h2 class='sec' id='{sid}'>{STAGE_LABEL.get(sid, sid)} "
                 f"<span class='count'>{len(hist)} round(s)</span> {chip(st.get('status', 'pending'))}</h2>")
        for h in hist:
            resp = {r["id"]: r for r in h.get("responses", [])}
            notes = ""
            for n in h["notes"]:
                r = resp.get(n["id"], {})
                action = r.get("action")
                notes += (f"<div class='note'><div class='meta'><span class='id'>{html.escape(n['id'])}</span>"
                          f"{chip(n['severity'])}</div>"
                          f"<div><div class='muted small'>{_inline(n['location'])} · {_inline(n['spec_ref'])}</div>"
                          f"<div class='what'>{_inline(n['issue'])}</div>"
                          + (f"<div class='sug'>→ {_inline(n['suggestion'])}</div>" if n.get("suggestion") else "")
                          + "</div><div class='ans'>"
                          + (f"{chip(action)} {_inline(r.get('detail', ''))}" if action
                             else "<span class='muted'>no answer</span>") + "</div></div>")
            label = "Human review" if h["round"] == "human" else f"Round {h['round']}"
            body += (f"<div class='card tight'><div class='round'>{label}"
                     f"<span class='muted small' style='font-weight:500'>{len(h['notes'])} note(s)</span></div>"
                     f"{notes or '<div class=empty>No notes.</div>'}</div>")
    if not any_:
        body += empty("No review rounds yet", "They appear here as soon as a reviewer sends notes.")
    return page("Reviews", body, active="/reviews", project=project, state=state)


def _agents_section(project, state):
    import agents_view
    return agents_view.fragment(project, state, limit=60)


def supervision_page(state, project=None):
    recs = state.d.get("supervision", [])
    body = header("Supervisor", "What the supervisor checked after each agent run: claims against the sim "
                  "journal, red flags in the diff, the hidden RTL.", "Review")
    if not recs:
        return page("Supervisor", body + empty("Nothing found", "Every agent run so far stayed within the rules."),
                    active="/supervision", project=project, state=state)
    for r in reversed(recs):
        rows = ""
        for f in r["findings"]:
            sev = "dismissed" if "dismissed" in f else f["severity"]
            note = f.get("dismissed") or f.get("reason", "")
            rows += (f"<div class='note'><div class='meta'>{chip(sev)}<span class='muted small'>"
                     f"{html.escape(f.get('source', ''))}</span></div>"
                     f"<div><div class='what'>{_inline(f['what'])}</div>"
                     + (f"<pre>{html.escape(f.get('evidence', '')[:1500])}</pre>" if f.get("evidence") else "")
                     + f"</div><div class='ans'>{_inline(note) or '<span class=muted>—</span>'}</div></div>")
        stop = chip("stopped the run", "red") if r["stopped"] else chip("recorded", "gray")
        body += (f"<div class='card tight{' alert' if r['stopped'] else ''}'><div class='round'>"
                 f"<span class='id'>{r['id']}</span> {html.escape(r['role'])} <code>{html.escape(r['step'])}</code>"
                 f"<span class='muted small' style='font-weight:500'>{r['time']}</span>"
                 f"<span style='margin-left:auto'>{stop}</span></div>"
                 + (f"<div style='padding:10px 18px 0' class='muted'>{_inline(r.get('review', ''))}</div>"
                    if r.get("review") else "")
                 + f"{rows}</div>")
    return page("Supervisor", body, active="/supervision", project=project, state=state)


def _value(v):
    if isinstance(v, bool):
        return chip("yes" if v else "no", "green" if v else "gray")
    if v is None or v == "" or v == []:
        return "<span class='muted'>—</span>"
    if isinstance(v, list):
        return " ".join(f"<code>{html.escape(str(x))}</code>" for x in v)
    if isinstance(v, dict):
        return "<code>" + html.escape(json.dumps(v)) + "</code>"
    return html.escape(str(v))


def rules_page(project, state):
    ok = state.d.get("rules_confirmed") == project.rules_fingerprint()
    right = chip("confirmed", "green") if ok else chip("not confirmed", "red")
    body = header("Rules", "Everything the manager enforces and the agents read. Change with "
                  "<code>vmanager.py rules set / edit / enable / disable</code>; the next run asks you "
                  "to confirm only what changed.", "Setup", right)
    if not ok:
        body += ("<div class='card alert'><div class='card-h'><h3>Confirm the rules</h3></div>"
                 "<p class='muted'>The run will not start until you confirm the current rules.</p>"
                 + form("/rules-confirm", [], "✓ Confirm these rules") + "</div>")
    cards = ""
    for rid, r in project.cfg["rules"].items():
        settings = {k: v for k, v in r.items() if k not in ("enabled", "kind", "about", "file")}
        kv = "".join(f"<dt>{html.escape(k)}</dt><dd>{_value(v)}</dd>" for k, v in settings.items())
        text = ""
        if "prompt" in r.get("kind", ""):
            text = (f"<details><summary>Text the agents read</summary><div class='prose'>"
                    f"{markdown(project.rule_text(rid))}</div></details>")
        cards += (f"<div class='card'><div class='card-h'><h3 class='mono' style='font-size:15px'>{rid}</h3><div>"
                  f"{chip('on', 'green', True) if r.get('enabled') else chip('off', 'gray', True)} "
                  f"{chip(r.get('kind', ''), 'slate')}</div></div>"
                  f"<p class='muted' style='margin:0'>{_inline(r.get('about', ''))}</p>"
                  + (f"<dl class='kv'>{kv}</dl>" if kv else "") + text + "</div>")
    body += f"<div class='grid2'>{cards}</div>"
    return page("Rules", body, active="/rules", project=project, state=state)


def _runspace_card(project, state):
    """The run space: its size, what the cleaner would free, and a button."""
    try:
        import cleanup
        items, total = cleanup.plan(project, state)
    except Exception:
        return ""
    if not total:
        return ""
    free = sum(s for _, s, _ in items)
    last = (state.d.get("last_cleanup") if state is not None else None) or {}
    lastline = (f" Last cleaned {html.escape(last['when'])}: {cleanup.human(last.get('freed', 0))} freed."
                if last.get("when") else "")
    auto = project.rule("cleanup").get("auto", True)
    btn = (form("/clean", [], f"Clean now (frees {cleanup.human(free)})") if items else
           "<span class='muted small'>Nothing to clean.</span>")
    return (f"<div class='card'><div class='card-h'><h3>Run space</h3>{chip(cleanup.human(total), 'slate')}</div>"
            f"<p class='muted' style='margin:4px 0 10px'>Simulation outputs in <code>runspace/</code>. "
            f"{'Cleaned automatically after every regression. ' if auto else ''}Kept: the newest passing runs of "
            f"each test, failing runs a bug points at, the coverage database, the newest build.{lastline}</p>"
            f"{btn}</div>")


def runs_page(project, state=None):
    logdir = project.path(".vai", "logs")
    rows = ""
    total = 0.0
    if os.path.isdir(logdir):
        for name in sorted(os.listdir(logdir), reverse=True)[:200]:
            try:
                with open(os.path.join(logdir, name)) as f:
                    d = json.load(f)
            except (OSError, ValueError):
                continue
            res = d.get("result", {})
            cost = float(res.get("total_cost_usd") or 0)
            total += cost
            summary = (res.get("structured_output") or {}).get("summary", res.get("subtype", ""))
            v = len(d.get("violations", []))
            when = f"{name[4:6]}/{name[6:8]} {name[9:11]}:{name[11:13]}" if len(name) > 13 else name
            ok = not res.get("is_error") and res.get("structured_output") is not None
            rows += (f"<tr><td class='muted mono'>{when}</td><td><b>{html.escape(str(d.get('role')))}</b></td>"
                     f"<td><code>{html.escape(str(d.get('label')))}</code></td>"
                     f"<td>{chip('ok', 'green') if ok else chip('failed', 'red')}</td>"
                     f"<td class='num'>${cost:.3f}</td>"
                     f"<td>{chip(f'{v} reverted', 'red') if v else '<span class=muted>—</span>'}</td>"
                     f"<td>{_inline(str(summary))}</td></tr>")
    body = header("Agent runs", f"Every agent run, newest first. Total ${total:.2f}.", "Setup")
    body += _runspace_card(project, state)
    body += ("<div class='tw' style='max-height:none'><table><thead><tr><th>When</th><th>Agent</th><th>Step</th>"
             "<th>Result</th><th class='num'>Cost</th><th>Ownership</th><th>Summary</th></tr></thead>"
             f"<tbody>{rows}</tbody></table></div>" if rows else empty("No agent runs yet", "Start with vmanager.py run."))
    return page("Agent runs", body, active="/runs", project=project, state=state)


# ---------------------------------------------------------------------------
# Static dashboard: one self-refreshing file per project, rewritten on every save
# ---------------------------------------------------------------------------
def write_static(project, state):
    cfg = project.rule("dashboard")
    if not cfg.get("enabled", True):
        return
    sections = [
        ("progress", "Progress", _main(progress_page(project, state, static=True))),
        ("coverage", "Coverage", _main(coverage_page(project, state)).replace("/doc?name=al#al-", "#al-")),
        ("agents", "Agents", header("Agents", "Who works now and what they say to each other.", "Overview")
         + _agents_section(project, state)),
        ("spec", "Verification spec", _main(doc_page(project, "spec"))),
        ("al", "Attribute list", _main(doc_page(project, "al")).replace("href='/coverage'", "href='#coverage'")),
        ("vp", "Verification plan", _main(doc_page(project, "vp"))),
        ("questions", "Questions", _main(questions_page(project, state, static=True))),
        ("help", "Help & words", _main(help_page(project, state))),
        ("trace", "Decisions in the AL", _main(doc_page(project, "spec_decisions_trace"))),
        ("decisions", "Decisions", _main(doc_page(project, "decisions"))),
        ("reviews", "Reviews", _main(reviews_page(state, project))),
        ("bugs", "Bugs & spec decisions", _main(bugs_page(state, project, static=True))),
        ("supervision", "Supervisor", _main(supervision_page(state, project))),
        ("runs", "Agent runs", _main(runs_page(project, state))),
    ]
    body = "".join(f"<section id='{sid}' style='padding-top:8px;margin-bottom:46px'>{content}</section>"
                   for sid, _title, content in sections)
    path = project.path(cfg.get("static_file", "vai_dashboard.html"))
    data = project.vai_dir("dashboard_live.js")
    rel = os.path.relpath(data, os.path.dirname(path)).replace(os.sep, "/")
    refresh = min(int(cfg.get("refresh_s", 30)), 10)
    nav = [(f"#{sid}", t) for sid, t, _ in sections]
    out = page(f"{project.block} verification", body, nav_items=nav, refresh=refresh,
               active="#progress", project=project, state=state, live_js=rel)
    side = _side("#progress", project, state, [("Sections", nav)], static=True)
    live = {"ver": _ver(side, body), "main": body, "side": side}
    with open(data + ".tmp", "w", encoding="utf-8") as f:
        f.write("// Written by the manager on every change.\nwindow.VAI_DASH = "
                + json.dumps(live).replace("</", "<\\/") + ";\n")
    os.replace(data + ".tmp", data)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(out)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------
def login_page(next_path="/", error=""):
    err = f"<div class='login-err'>{html.escape(error)}</div>" if error else ""
    return (f"<!doctype html><html><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>Sign in</title><style>{CSS}"
            ".login{min-height:100vh;display:grid;place-items:center;"
            "background:linear-gradient(160deg,#0b1224 0%,#13204a 55%,#1e3a8a 100%)}"
            ".login .card{width:min(380px,92vw);padding:28px 28px 24px}"
            ".login .logo{margin-bottom:14px}.login h1{margin:0 0 4px;font-size:22px}"
            ".login button{width:100%;justify-content:center;margin-top:14px}"
            ".login-err{color:#b91c1c;background:#fef2f2;border:1px solid #fecaca;border-radius:10px;"
            "padding:8px 10px;font-size:13px;margin:12px 0 0}</style></head><body>"
            f"<div class='login'><form class='card' method='post' action='/login'>"
            f"<div class='logo'>VAI</div><h1>Verification dashboard</h1>"
            f"<div class='muted small'>Internal network only. Sign in with the dashboard password.</div>{err}"
            f"<input type='hidden' name='next' value='{html.escape(next_path)}'>"
            f"<label class='f'>Password</label>"
            f"<input type='password' name='password' autofocus autocomplete='current-password' required>"
            f"<button>Sign in</button></form></div></body></html>")


def make_handler(project_root, commands, gate=None):
    class Handler(BaseHTTPRequestHandler):
        def _client(self):
            return self.client_address[0]

        def _plain(self, status, text):
            data = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _redirect(self, where, cookie=None):
            self.send_response(303)
            self.send_header("Location", where)
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()

        def _guard(self, url, body=None):
            """True when the request may go on; otherwise the answer is already sent."""
            if gate is None:
                return True
            if not gate.network_ok(self._client()):
                self._plain(403, "Forbidden: this dashboard answers only on the internal network (VPN).")
                return False
            if url.path == "/login":
                if self.command == "GET":
                    nxt = urllib.parse.parse_qs(url.query).get("next", ["/"])[0]
                    self._send(login_page(webauth.safe_next(nxt)))
                    return False
                fields = {k: v[0] for k, v in urllib.parse.parse_qs(body or "").items()}
                nxt = webauth.safe_next(fields.get("next", "/"))
                if gate.locked(self._client()):
                    self._send(login_page(nxt, "Too many wrong passwords: try again in a few minutes."), 429)
                    return False
                token = gate.login(self._client(), fields.get("password", ""))
                if token:
                    self._redirect(nxt, gate.cookie(token))
                else:
                    self._send(login_page(nxt, "Wrong password."), 401)
                return False
            if url.path == "/logout":
                gate.logout(self.headers.get("Cookie"))
                self._redirect("/login", f"{webauth.COOKIE}=; Path=/; Max-Age=0")
                return False
            if not gate.session_ok(self.headers.get("Cookie")):
                if self.command == "GET":
                    self._redirect("/login?next=" + urllib.parse.quote(self.path, safe=""))
                else:
                    self._plain(401, "Sign in first.")
                return False
            return True

        def _load(self):
            project = Project(project_root)
            return project, State(project)

        def _send(self, body, status=200):
            data = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _static(self, project, rel):
            base = os.path.realpath(project.path("site"))
            full = os.path.realpath(os.path.join(base, urllib.parse.unquote(rel)))
            if not full.startswith(base + os.sep) or not os.path.isfile(full):
                self._send(page("Not found", "<p>The site has no such page yet: "
                                "<code>vmanager.py site</code> builds it.</p>", project=project), 404)
                return
            types_ = {".html": "text/html; charset=utf-8", ".css": "text/css",
                      ".js": "application/javascript", ".svg": "image/svg+xml",
                      ".png": "image/png", ".json": "application/json"}
            with open(full, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", types_.get(os.path.splitext(full)[1], "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            if not self._guard(url):
                return
            q = urllib.parse.parse_qs(url.query)
            project, state = self._load()
            if url.path == "/":
                self._send(progress_page(project, state, acted=bool(q.get("acted"))))
            elif url.path == "/raw":       # the markdown of a document, as a download
                name = urllib.parse.parse_qs(url.query).get("name", [""])[0]
                path = {"spec": project.derived_spec_file(), "al": project.al_file(),
                        "vp": project.vp_file()}.get(name)
                if not path or not os.path.exists(path):
                    self._send(page("Not found", "<p>Not found.</p>"), 404)
                    return
                with open(path, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/markdown; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{os.path.basename(path)}"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif url.path == "/questions" or (url.path == "/doc" and q.get("name", [""])[0] == "spec_questions"):
                self._send(questions_page(project, state))
            elif url.path == "/help":
                self._send(help_page(project, state))
            elif url.path == "/doc":
                self._send(doc_page(project, q.get("name", [""])[0]))
            elif url.path == "/coverage":
                self._send(coverage_page(project, state))
            elif url.path == "/reviews":
                self._send(reviews_page(state, project))
            elif url.path == "/rules":
                self._send(rules_page(project, state))
            elif url.path == "/runs":
                self._send(runs_page(project, state))
            elif url.path == "/agents" and q.get("frag"):
                import agents_view
                self._send(agents_view.body(project, state))
            elif url.path == "/agents":
                import agents_view
                self._send(page("Agents", header("Agents", "Who works now and what they say to each other.", "Overview")
                                + agents_view.fragment(project, state, reload_s=5, src='/agents?frag=1'),
                                active="/agents", project=project, state=state, live=0))
            elif url.path == "/bugs":
                self._send(bugs_page(state, project))
            elif url.path == "/supervision":
                self._send(supervision_page(state, project))
            elif url.path.startswith("/site/"):
                self._static(project, url.path[len("/site/"):] or "index.html")
            else:
                self._send(page("Not found", "<p>Not found.</p>", project=project, state=state), 404)

        def do_POST(self):
            length = min(int(self.headers.get("Content-Length", 0) or 0), 1 << 20)
            raw = self.rfile.read(length).decode(errors="replace")
            if not self._guard(urllib.parse.urlparse(self.path), raw):
                return
            fields = {k: v[0] for k, v in urllib.parse.parse_qs(raw).items()}
            if fields.get("token") != TOKEN:
                self._send(page("Refused", "<p>Stale form: reload the page.</p>"), 403)
                return
            project, state = self._load()
            action = self.path.lstrip("/")
            fields.setdefault("text", "")
            args = types.SimpleNamespace(**fields)
            if action == "explain":   # explain the waiting items now (one question_writer run)
                import vmanager
                rc, msg = vmanager.explain_now(project, state)
                self._send(page("Explain", header("Explain", "The question writer explains what waits for you.",
                                                  "Overview")
                                + f"<div class='card{' alert' if rc else ''}'><p>{html.escape(msg)}</p>"
                                  "<a class='btn' href='/'>Back to progress →</a></div>", active="/",
                                project=project), 200 if rc == 0 else 409)
                return
            if action == "clean":    # the run space cleaner (a program; only inside runspace/)
                import cleanup
                cleanup.clean(project, state, quiet=True)
                self.send_response(303)
                self.send_header("Location", "/runs")
                self.end_headers()
                return
            if action == "submit":   # the Start run button: a grid job, only when pressed
                import vmanager
                rc, msg = vmanager.submit(project, wait=True)
                self._send(submit_page(project, rc, msg), 200 if rc == 0 else 409)
                return
            empty = empty_form(action, fields)
            if empty:
                self._send(note_page(project, empty), 400)
                return
            try:
                if action == "rules-confirm":
                    args = types.SimpleNamespace(action="confirm", args=[])
                    commands["rules"](project, state, args)
                elif action in commands:
                    commands[action](project, state, args)
                else:
                    self._send(page("Not found", "<p>Unknown action.</p>"), 404)
                    return
            except (SystemExit, KeyError, ValueError, TypeError, IndexError) as e:
                # a refused or incomplete form: say why, never drop the connection
                msg = str(e.code if isinstance(e, SystemExit) else e) or "This form could not be used."
                msg = {"empty answer": EMPTY_NOTE["answer"], "empty decision": EMPTY_NOTE["resolve"]}.get(msg, msg)
                self._send(note_page(project, msg), 400)
                return
            self.send_response(303)
            acted = action in ("approve", "reject", "answer", "resolve", "bug", "rule-change", "rules-confirm")
            self.send_header("Location", "/?acted=1" if acted else "/")
            self.end_headers()

    return Handler


def serve(project_root, commands, host=None, port=None, share=None, background=False):
    """Serve the dashboard. Local only by default; `share` (or the dashboard rule's
    `share: true`) serves it on the network address, internal network + password only."""
    cfg = Project(project_root).rule("dashboard")
    share = cfg.get("share", False) if share is None else share
    host = host or (cfg.get("share_host", "0.0.0.0") if share else cfg.get("host", "127.0.0.1"))
    port = int(port or cfg.get("port", 8765))
    gate = None
    if share or not webauth.is_loopback(host):
        if not webauth.has_password():
            if not sys.stdin.isatty() or not webauth.ask_password():
                raise SystemExit("the shared dashboard needs a password first: vmanager.py web-password")
        gate = webauth.Gate(cfg)
        global SHARED
        SHARED = True
    server = ThreadingHTTPServer((host, port), make_handler(project_root, commands, gate))
    scheme = "http"
    if cfg.get("tls_cert") and cfg.get("tls_key"):
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cfg["tls_cert"], cfg["tls_key"])
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        scheme = "https"
    tail = "" if background else "  (Ctrl-C to stop)"
    if gate is None:
        print(f"dashboard on {scheme}://{host}:{port}/  (this machine only){tail}")
    else:
        names, addrs = webauth.local_addresses()
        if host not in ("0.0.0.0", "::"):
            names, addrs = [], [host]
        print("dashboard shared on the internal network (VPN), password required" + tail)
        for a in names + addrs:
            print(f"  {scheme}://{a}:{port}/")
        print("  allowed client networks: " + ", ".join(str(n) for n in gate.networks))
        if scheme == "http":
            print("  note: plain http — traffic inside the network is not encrypted (set tls_cert/tls_key for https)")
    if background:
        import threading
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
