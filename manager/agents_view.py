"""The agents view: who is working now, and who said what to whom.

Drawn by the manager from the state (`active`, `last_runs`, `events`, open
items), never by an agent, so it is live and exact. Three places:

- `site/agents.html` in the project site, rewritten on every state save and
  updating itself in place every few seconds from site/data/agents_frag.js (manager-written);
- the dashboard's Agents page (`vmanager.py web`, /agents);
- a section of the static vai_dashboard.html.

Pure SVG + a little vanilla JS, no external resources: it works from file://.
"""

import html
import json
import math
import os

import pipeline

# (x, y) of each node on a 1380 x 620 canvas, and the lanes behind them.
POS = {
    "spec_analyst": (90, 250), "spec_reviewer": (90, 400),
    "human": (860, 60),
    "al_author": (300, 250), "al_reviewer_1": (240, 400), "al_reviewer_2": (360, 400),
    "vp_author": (510, 250), "vp_reviewer": (510, 400),
    "environment_author": (680, 250), "environment_guide": (680, 400),
    "uvm_agents_author": (800, 250),
    "refmodel_author": (920, 250), "refmodel_reviewer": (920, 400),
    "sequences_author": (1040, 250), "sequences_reviewer": (1040, 400),
    "coverage_author": (1160, 250), "coverage_reviewer": (1160, 400),
    "sva_author": (1280, 250), "sva_reviewer": (1280, 400),
    "debug_runner": (1450, 215), "failure_analyst": (1450, 325), "failure_reviewer": (1450, 435),
    "supervisor": (690, 555), "manager": (930, 555), "site_author": (1170, 555),
    "question_writer": (1060, 60),
}
LANES = [("Spec", 15, 150), ("AL", 180, 250), ("VP", 435, 150), ("Build", 610, 735), ("Debug & closure", 1370, 170)]
NODE_W, NODE_H = 112, 44

LABEL = {"spec_analyst": "Spec analyst", "spec_reviewer": "Spec reviewer", "human": "You", "manager": "Manager", "al_reviewer_1": "AL reviewer 1",
         "al_reviewer_2": "AL reviewer 2", "environment_author": "Environment",
         "environment_guide": "Env guide", "uvm_agents_author": "UVM agents",
         "refmodel_author": "Ref model", "refmodel_reviewer": "Ref model rev.",
         "sequences_author": "Sequences", "sequences_reviewer": "Sequences rev.",
         "coverage_author": "Coverage", "coverage_reviewer": "Coverage rev.",
         "sva_author": "SVA", "sva_reviewer": "SVA reviewer", "debug_runner": "Run & debug",
         "supervisor": "Supervisor", "site_author": "Site", "al_author": "AL author",
         "vp_author": "VP author", "vp_reviewer": "VP reviewer",
         "failure_analyst": "Failure analyst", "failure_reviewer": "Failure skeptic",
         "question_writer": "Question writer"}

STATUS_COLOR = {"running": "#3b82f6", "waiting": "#f59e0b", "blocked": "#ef4444",
                "failed": "#e11d48", "done": "#10b981", "idle": "#94a3b8",
                "needs you": "#ef4444", "ok": "#10b981"}
# Message kinds in a few families, so the colours stay readable.
KIND_GROUPS = [
    ("Review", [("notes", "#f59e0b"), ("approve", "#10b981"), ("answers", "#0ea5e9")]),
    ("Discussion", [("merge", "#8b5cf6"), ("confirm", "#a78bfa")]),
    ("Flow", [("handoff", "#6366f1"), ("input", "#94a3b8"), ("holes", "#f97316"),
              ("failure", "#fb7185"), ("verdict", "#0891b2")]),
    ("Requests", [("change_request", "#14b8a6"), ("cr_answer", "#2dd4bf"),
                  ("rule_change", "#a855f7"), ("fact_problem", "#64748b")]),
    ("You", [("question", "#ec4899"), ("answer", "#f472b6"), ("gate", "#e11d48"),
             ("decision", "#be123c")]),
    ("Alerts", [("escalation", "#ef4444"), ("finding", "#dc2626"), ("ownership", "#b91c1c"),
                ("dut_bug", "#9f1239")]),
]
KIND_COLOR = {k: c for _g, kinds in KIND_GROUPS for k, c in kinds}

CSS = """
.av{--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--soft:#f8fafc;--card:#fff;
 font-family:Inter,ui-sans-serif,system-ui,-apple-system,'Segoe UI',sans-serif;color:var(--ink);
 font-size:14px;line-height:1.45}
.av *{box-sizing:border-box}
.av .stats{display:grid;grid-template-columns:2fr 1fr 1fr 1fr;gap:14px;margin:4px 0 16px}
.av .stat{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;
 box-shadow:0 1px 2px rgba(15,23,42,.04)}
.av .stat .k{font-size:11.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);font-weight:600}
.av .stat .v{font-size:22px;font-weight:700;margin-top:4px;display:flex;align-items:center;gap:9px}
.av .stat .s{font-size:12.5px;color:var(--muted);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.av .stat.alert{border-color:#fecaca;background:linear-gradient(180deg,#fff,#fef2f2)}
.av .stat.alert .v{color:#dc2626}
.av .live{width:10px;height:10px;border-radius:50%;background:#3b82f6;position:relative;flex:none}
.av .live:after{content:'';position:absolute;inset:-5px;border-radius:50%;border:2px solid #3b82f6;
 animation:avring 1.6s ease-out infinite}
.av .live.off{background:#94a3b8}.av .live.off:after{display:none}
@keyframes avring{from{opacity:.8;transform:scale(.5)}to{opacity:0;transform:scale(1.6)}}
.av .card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px 18px;
 box-shadow:0 1px 3px rgba(15,23,42,.05),0 8px 24px -12px rgba(15,23,42,.08);margin-bottom:16px}
.av .card-h{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:10px}
.av .card-h h3{margin:0;font-size:15px;font-weight:700}
.av .pills{display:flex;flex-wrap:wrap;gap:6px}
.av .pill{display:inline-flex;align-items:center;gap:6px;font-size:12px;padding:3px 10px;border-radius:999px;
 background:var(--soft);border:1px solid var(--line);color:#334155;white-space:nowrap}
.av .pill i{width:8px;height:8px;border-radius:50%;display:inline-block}
.av .kinds{display:flex;flex-wrap:wrap;gap:8px 18px;margin-top:12px;padding-top:12px;border-top:1px dashed var(--line)}
.av .kinds .g{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.av .kinds .gl{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:600;margin-right:2px}
.av .tag{display:inline-block;font-size:11.5px;font-weight:600;padding:2px 8px;border-radius:6px;white-space:nowrap}
.av .hint{font-size:12.5px;color:var(--muted);margin:10px 0 0}
.av svg{width:100%;height:auto;display:block;border-radius:12px;background:
 radial-gradient(circle at 1px 1px,#e2e8f0 1px,transparent 0) 0 0/22px 22px,#fbfcfe}
.av .lane{fill:#eef2f8;opacity:.85}.av .lane-t{font-size:12px;fill:#64748b;font-weight:700;letter-spacing:.08em}
.av .node rect{fill:#fff;stroke-width:2;filter:drop-shadow(0 2px 4px rgba(15,23,42,.10))}
.av .node text{font-size:12.5px;text-anchor:middle;fill:#0f172a;font-weight:600}
.av .node .sub{font-size:10.5px;fill:#64748b;font-weight:500}
.av .node{cursor:pointer;transition:opacity .2s}.av .node:hover rect{stroke-width:3}
.av .node.dim{opacity:.2}.av .edge{transition:opacity .2s}.av .edge.dim{opacity:.05}
.av .node.running rect{animation:avpulse 1.4s ease-in-out infinite}
@keyframes avpulse{50%{stroke-width:5;filter:drop-shadow(0 0 8px rgba(59,130,246,.65))}}
.av .edge{fill:none;opacity:.5;stroke-linecap:round}.av .edge.recent{opacity:.95;stroke-dasharray:8 6;
 animation:avflow 1s linear infinite}
@keyframes avflow{to{stroke-dashoffset:-28}}
.av .feed{max-height:520px;overflow:auto;margin:0 -6px}
.av .row{display:grid;grid-template-columns:92px 270px 118px 1fr 86px;gap:12px;align-items:start;
 padding:9px 6px;border-bottom:1px solid #f1f5f9;border-radius:8px}
.av .row:hover{background:var(--soft)}
.av .row.head{position:sticky;top:0;background:#fff;z-index:1;font-size:11.5px;text-transform:uppercase;
 letter-spacing:.06em;color:var(--muted);font-weight:600;border-bottom:1px solid var(--line)}
.av .t{color:var(--muted);font-size:12.5px;font-variant-numeric:tabular-nums}
.av .who{display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:13px}
.av .who .ar{color:#94a3b8}
.av .av-chip{display:inline-flex;align-items:center;gap:6px;font-weight:600}
.av .av-chip b{width:22px;height:22px;border-radius:50%;display:inline-grid;place-items:center;color:#fff;
 font-size:10px;font-weight:700}
.av .msg{color:#334155;word-break:break-word}
.av .stage{font-size:11.5px;color:var(--muted);background:var(--soft);border:1px solid var(--line);
 border-radius:6px;padding:1px 7px;justify-self:start}
.av .empty{color:var(--muted);padding:18px 6px}
.av .filter{font-size:12.5px;color:#1d4ed8}
.av.stale .av-body{opacity:.6;transition:opacity .3s}
@media (max-width:900px){.av .stats{grid-template-columns:1fr 1fr}
 .av .row{grid-template-columns:1fr}.av .row.head{display:none}}
"""

JS = """
(function(){
  var root=document.currentScript.parentNode, sel=null, last=null, busy=false;
  function apply(){
    root.querySelectorAll('.node').forEach(function(n){
      var on=!sel||n.dataset.role===sel||(sel&&root.querySelector('.edge[data-a="'+sel+'"][data-b="'+n.dataset.role+'"],.edge[data-a="'+n.dataset.role+'"][data-b="'+sel+'"]'));
      n.classList.toggle('dim',!on);});
    root.querySelectorAll('.edge').forEach(function(e){
      e.classList.toggle('dim',!!sel&&e.dataset.a!==sel&&e.dataset.b!==sel);});
    root.querySelectorAll('.row[data-a]').forEach(function(r){
      r.style.display=(!sel||r.dataset.a===sel||r.dataset.b===sel)?'':'none';});
    var f=root.querySelector('.filter');
    if(f)f.textContent=sel?('Showing only '+sel+' · click again or Esc for all'):'';
    try{if(sel)history.replaceState(null,'','#agent='+sel);else history.replaceState(null,'',location.pathname+location.search);}catch(e){}
  }
  root.addEventListener('click',function(e){var n=e.target.closest&&e.target.closest('.node');
    if(!n||!root.contains(n))return;sel=(sel===n.dataset.role)?null:n.dataset.role;apply();});
  document.addEventListener('keydown',function(e){if(e.key==='Escape'){sel=null;apply();}});
  var m=location.hash.match(/agent=([\\w]+)/);if(m){sel=m[1];}apply();
  // Live update in place: only the content is replaced, and only when it changed
  // (no page reload, so no flash, no jump to the top, the filter stays).
  var body=root.querySelector('.av-body');
  function swap(html){
    root.classList.remove('stale');
    if(typeof html!=='string'||html===last)return;
    if(last===null){last=html;if(body.innerHTML.length)return;}
    last=html;body.innerHTML=html;apply();
  }
  function fail(){root.classList.add('stale');}
  function tick(){
    if(busy||document.hidden)return;busy=true;
    var done=function(){busy=false;};
    if(root.dataset.src&&location.protocol!=='file:'){
      fetch(root.dataset.src,{cache:'no-store',credentials:'same-origin'}).then(function(r){
        if(!r.ok)throw r;return r.text();}).then(swap,fail).then(done,done);
    }else if(root.dataset.js){
      var sc=document.createElement('script');sc.src=root.dataset.js+'?t='+Date.now();
      sc.onload=function(){swap(window.VAI_AGENTS_FRAG);sc.remove();done();};
      sc.onerror=function(){fail();sc.remove();done();};
      document.head.appendChild(sc);
    }else{done();}
  }
  var r=parseInt(root.dataset.reload||'0',10);
  if(r){last=body.innerHTML;setInterval(tick,r*1000);
    document.addEventListener('visibilitychange',function(){if(!document.hidden)tick();});}
})();
"""


def _role_stages():
    out = {}
    for sid, author, _task, reviewers, _two in pipeline.STAGES:
        for r in ([author] if author else []) + reviewers:
            out.setdefault(r, []).append(sid)
    for r in ("debug_runner", "failure_analyst", "failure_reviewer"):
        out.setdefault(r, []).extend(["debug", "closure"])
    return out


def statuses(project, state):
    """role -> (status, detail line)."""
    active = state.d.get("active") or {}
    last = state.d.get("last_runs", {})
    stages = state.d["stages"]
    open_esc = {e["stage"].split(":")[0] for e in state.d["escalations"] if e["status"] == "open"}
    open_cr = {}
    for c in state.d["change_requests"]:
        if c["status"] in ("open", "escalated"):
            open_cr[c["owner_role"]] = open_cr.get(c["owner_role"], 0) + 1
    out = {}
    for role, sts in _role_stages().items():
        lr = last.get(role)
        if active.get("role") == role:
            out[role] = ("running", f"{active['label']} since {active['since'][11:]}")
        elif any(s in open_esc for s in sts):
            out[role] = ("blocked", "stage escalated: waits for you")
        elif lr and not lr["ok"]:
            out[role] = ("failed", f"last run failed: {lr['label']}")
        elif open_cr.get(role):
            out[role] = ("waiting", f"{open_cr[role]} change request(s) to do")
        elif any(stages.get(s, {}).get("status") == "in_progress" for s in sts):
            out[role] = ("waiting", "its stage is in progress")
        elif lr and all(stages.get(s, {}).get("status") == "done" for s in sts):
            out[role] = ("done", f"last: {lr['label']} {lr['t'][11:]}")
        elif lr:
            out[role] = ("done", f"last: {lr['label']} {lr['t'][11:]}")
        else:
            out[role] = ("idle", "not run yet")
    for role in ("supervisor", "site_author", "question_writer"):
        lr = last.get(role)
        if active.get("role") == role:
            out[role] = ("running", f"{active['label']}")
        elif lr:
            out[role] = ("done" if lr["ok"] else "failed", f"last: {lr['label']} {lr['t'][11:]}")
        else:
            out[role] = ("idle", "not run yet")
    waits = len(state.blockers())
    out["human"] = ("needs you", f"{waits} item(s) wait for you") if waits else ("ok", "nothing waits for you")
    out["manager"] = ("running" if active else "ok",
                      f"{state.d['runs']} runs · ${state.d['cost_usd']:.2f}")
    return out


def _edges(events):
    agg = {}
    n = len(events)
    for i, e in enumerate(events):
        a, b = e["from"], e["to"]
        if a not in POS or b not in POS or a == b:
            continue
        g = agg.setdefault((a, b), {"count": 0, "kinds": {}, "last": None, "recent": False})
        g["count"] += int(e.get("count") or 1)
        g["kinds"][e["kind"]] = g["kinds"].get(e["kind"], 0) + 1
        g["last"] = e
        if i >= n - 6:
            g["recent"] = True
    return agg


def _edge_path(a, b, both):
    (x1, y1), (x2, y2) = POS[a], POS[b]
    dx, dy = x2 - x1, y2 - y1
    d = math.hypot(dx, dy) or 1
    # stop at the node border
    sx, sy = x1 + dx / d * 30, y1 + dy / d * 26
    ex, ey = x2 - dx / d * 34, y2 - dy / d * 30
    bend = 0.18 if both else 0.08
    mx, my = (sx + ex) / 2 - dy * bend, (sy + ey) / 2 + dx * bend
    return f"M{sx:.0f},{sy:.0f} Q{mx:.0f},{my:.0f} {ex:.0f},{ey:.0f}"


def svg(project, state):
    st = statuses(project, state)
    agg = _edges(state.d.get("events", []))
    parts = ['<svg viewBox="0 0 1550 620" xmlns="http://www.w3.org/2000/svg">',
             "<defs>"]
    for k, c in list(KIND_COLOR.items()) + [("default", "#64748b")]:
        parts.append(f'<marker id="av-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
                     f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" '
                     f'fill="{c}"/></marker>')
    parts.append("</defs>")
    for name, x, w in LANES:
        parts.append(f'<rect class="lane" x="{x}" y="160" width="{w}" height="310" rx="12"/>'
                     f'<text class="lane-t" x="{x + 14}" y="184">{name.upper()}</text>')
    for (a, b), g in sorted(agg.items(), key=lambda kv: kv[1]["recent"]):
        kind = max(g["kinds"], key=g["kinds"].get)
        color = KIND_COLOR.get(kind, "#64748b")
        width = 1.5 + min(6, math.log2(1 + g["count"]))
        last = g["last"]
        tip = (f"{LABEL.get(a, a)} → {LABEL.get(b, b)}: {g['count']} message(s) "
               f"({', '.join(f'{k} {v}' for k, v in g['kinds'].items())})\n"
               f"last {last['t']}: [{last['kind']}] {last['text']}")
        parts.append(f'<path class="edge{" recent" if g["recent"] else ""}" data-a="{a}" data-b="{b}" '
                     f'd="{_edge_path(a, b, (b, a) in agg)}" stroke="{color}" stroke-width="{width:.1f}" '
                     f'marker-end="url(#av-{kind if kind in KIND_COLOR else "default"})">'
                     f"<title>{html.escape(tip)}</title></path>")
    for role, (x, y) in POS.items():
        status, detail = st.get(role, ("idle", ""))
        color = STATUS_COLOR.get(status, "#9ca3af")
        label = LABEL.get(role, role)
        parts.append(
            f'<g class="node {status.replace(" ", "-")}" data-role="{role}">'
            f'<title>{html.escape(f"{label} ({role}) — {status}: {detail}")}</title>'
            f'<rect x="{x - NODE_W / 2}" y="{y - NODE_H / 2}" width="{NODE_W}" height="{NODE_H}" rx="10" '
            f'stroke="{color}"/>'
            f'<circle cx="{x - NODE_W / 2 + 11}" cy="{y - 8}" r="5" fill="{color}"/>'
            f'<text x="{x + 5}" y="{y - 3}">{html.escape(label)}</text>'
            f'<text class="sub" x="{x}" y="{y + 13}">{html.escape(status)}</text></g>')
    parts.append("</svg>")
    return "".join(parts)


def _initials(role):
    label = LABEL.get(role, role)
    parts = [p for p in label.replace(".", "").split() if p]
    return (parts[0][0] + (parts[1][0] if len(parts) > 1 else parts[0][1:2])).upper() if parts else "?"


def _chip(role, st):
    color = STATUS_COLOR.get(st.get(role, ("idle", ""))[0], "#94a3b8")
    return (f"<span class='av-chip'><b style='background:{color}'>{html.escape(_initials(role))}</b>"
            f"{html.escape(LABEL.get(role, role))}</span>")


def _tag(kind):
    c = KIND_COLOR.get(kind, "#64748b")
    return (f"<span class='tag' style='color:{c};background:{c}1a;border:1px solid {c}33'>"
            f"{html.escape(kind.replace('_', ' '))}</span>")


def body(project, state, limit=150):
    st = statuses(project, state)
    active = state.d.get("active")
    events = state.d.get("events", [])
    waits = state.blockers()

    if active:
        now = (f"<div class='stat'><div class='k'>Working now</div><div class='v'><i class='live'></i>"
               f"{html.escape(LABEL.get(active['role'], active['role']))}</div>"
               f"<div class='s'><code>{html.escape(active['label'])}</code> · since {active['since'][11:]}"
               + (f" · attempt {active['attempt']}" if active.get("attempt", 1) > 1 else "") + "</div></div>")
    else:
        now = ("<div class='stat'><div class='k'>Working now</div><div class='v'><i class='live off'></i>"
               "Nobody</div><div class='s'>" + ("stopped: waiting for you" if waits else "no agent is running")
               + "</div></div>")
    stats = (now
             + f"<div class='stat{' alert' if waits else ''}'><div class='k'>Waiting for you</div>"
               f"<div class='v'>{len(waits)}</div><div class='s'>"
               + ("sign-offs, questions, escalations" if waits else "nothing to do") + "</div></div>"
             + f"<div class='stat'><div class='k'>Messages</div><div class='v'>{len(events)}</div>"
               f"<div class='s'>between agents and you</div></div>"
             + f"<div class='stat'><div class='k'>Agent runs</div><div class='v'>{state.d['runs']}</div>"
               f"<div class='s'>${state.d['cost_usd']:.2f} spent</div></div>")

    status_pills = "".join(f"<span class='pill'><i style='background:{c}'></i>{k}</span>"
                           for k, c in STATUS_COLOR.items() if k not in ("ok", "needs you"))
    kinds = "".join(
        "<div class='g'><span class='gl'>" + g + "</span>"
        + "".join(_tag(k) for k, _c in ks) + "</div>" for g, ks in KIND_GROUPS)

    rows = ""
    for e in reversed(events[-limit:]):
        rows += (f"<div class='row' data-a='{html.escape(e['from'])}' data-b='{html.escape(e['to'])}'>"
                 f"<span class='t'>{e['t'][5:10].replace('-', '/')} {e['t'][11:16]}</span>"
                 f"<span class='who'>{_chip(e['from'], st)}<span class='ar'>→</span>{_chip(e['to'], st)}</span>"
                 f"<span>{_tag(e['kind'])}</span>"
                 f"<span class='msg'>{html.escape(e['text'])}</span>"
                 + (f"<span class='stage'>{html.escape(e['stage'])}</span>" if e.get("stage") else "<span></span>")
                 + "</div>")
    feed = ("<div class='feed'><div class='row head'><span>When</span><span>From → to</span><span>Kind</span>"
            "<span>Message</span><span>Stage</span></div>"
            + (rows or "<div class='empty'>No messages yet: they appear as soon as the first agent runs.</div>")
            + "</div>")

    import web
    return (f"<div class='stats'>{stats}</div>" + web.runner_card(project, static=True) +
            f"<div class='card'><div class='card-h'><h3>The team</h3><div class='pills'>{status_pills}</div></div>"
            f"{svg(project, state)}<div class='kinds'>{kinds}</div>"
            "<p class='hint'>Thicker arrow = more messages · moving arrows = the latest · hover for details · "
            "click an agent to follow only its messages.</p></div>"
            f"<div class='card'><div class='card-h'><h3>Messages</h3><span class='filter'></span></div>{feed}</div>")


def fragment(project, state, reload_s=None, limit=150, src=None, js=None):
    """The agents view. With reload_s it updates itself in place: from `src` (a URL on the
    dashboard server) or, opened from disk, from the `js` data file the manager rewrites."""
    attrs = f" data-reload='{reload_s}'" if reload_s else ""
    attrs += f" data-src='{html.escape(src)}'" if src else ""
    attrs += f" data-js='{html.escape(js)}'" if js else ""
    return (f"<div class='av'{attrs}><style>{CSS}</style>"
            f"<div class='av-body'>{body(project, state, limit)}</div><script>{JS}</script></div>")


SITE_PAGE = "site/agents.html"
FRAG_JS = "site/data/agents_frag.js"

PAGE_CSS = """
body{margin:0;background:#f1f5f9;font-family:Inter,ui-sans-serif,system-ui,-apple-system,'Segoe UI',sans-serif}
.top{background:linear-gradient(120deg,#0f172a 0%,#1e3a8a 60%,#2563eb 100%);color:#fff;padding:22px 32px 64px}
.top .bar{max-width:1440px;margin:0 auto;display:flex;align-items:center;justify-content:space-between;gap:16px}
.top h1{margin:0;font-size:22px;font-weight:700;letter-spacing:-.01em}
.top .sub{opacity:.75;font-size:13.5px;margin-top:4px}
.top a{color:#fff;text-decoration:none;font-size:13.5px;background:rgba(255,255,255,.12);
 border:1px solid rgba(255,255,255,.25);padding:7px 14px;border-radius:999px}
.top a:hover{background:rgba(255,255,255,.2)}
.top .livebadge{display:inline-flex;align-items:center;gap:7px;font-size:12px;background:rgba(16,185,129,.18);
 border:1px solid rgba(16,185,129,.45);padding:4px 10px;border-radius:999px;margin-left:10px;vertical-align:middle}
.top .livebadge i{width:7px;height:7px;border-radius:50%;background:#34d399;box-shadow:0 0 0 3px rgba(52,211,153,.25)}
main{max-width:1440px;margin:-44px auto 40px;padding:0 32px}
"""


def write_site_page(project, state):
    """site/agents.html: a full page in the project site, rewritten by the manager."""
    path = project.path(*SITE_PAGE.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    back = ("<a href='index.html'>← Project site</a>" if os.path.exists(project.path("site", "index.html"))
            else "")
    refresh = project.rule("site").get("agents_refresh_s", 5)
    name = project.cfg.get("project_name") or project.block
    page = (f"<!doctype html><html><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(project.block.upper())} · Agents</title><style>{PAGE_CSS}</style></head>"
            f"<body><div class='top'><div class='bar'><div><h1>{html.escape(project.block.upper())} "
            f"verification · Agents<span class='livebadge'><i></i>Live · every {refresh}s</span></h1>"
            f"<div class='sub'>{html.escape(name)} — who is working, and what they say to each other</div>"
            f"</div>{back}</div></div><main>"
            f"{fragment(project, state, reload_s=refresh, js='data/agents_frag.js')}</main></body></html>")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(page)
    os.replace(tmp, path)
    # The live part alone, for the page's in-place update (a script works from file://).
    data = project.path(*FRAG_JS.split("/"))
    os.makedirs(os.path.dirname(data), exist_ok=True)
    text = json.dumps(body(project, state)).replace("</", "<\\/")
    with open(data + ".tmp", "w", encoding="utf-8") as f:
        f.write("// Written by the manager on every change. Do not edit.\nwindow.VAI_AGENTS_FRAG = " + text + ";\n")
    os.replace(data + ".tmp", data)


def summary_json(project, state):
    """Statuses for facts.js, so the site's own pages can show them too."""
    return {role: {"status": s, "detail": d} for role, (s, d) in statuses(project, state).items()}
