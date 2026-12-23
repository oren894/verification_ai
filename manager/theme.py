"""One look for every page: the dashboard, the static progress page and the project site.

The same palette and components as the agents view (agents_view.py). The manager
also copies THEME_CSS to `site/data/vai-theme.css`, so the pages the site author
writes look like the rest.
"""

STATUS = {  # stage / agent status -> chip class
    "done": "green", "approved": "green", "hit": "green", "yes": "green", "fixed": "green",
    "resolved": "green", "applied": "green", "pass": "green", "ok": "green",
    "in_progress": "blue", "running": "blue", "answers": "blue",
    "pending": "gray", "idle": "gray", "not run": "gray", "no": "gray", "skipped": "gray",
    "partial": "amber", "waiting": "amber", "major": "amber", "open": "amber",
    "missed": "red", "blocker": "red", "blocked": "red", "failed": "red", "rejected": "red",
    "escalated": "red", "critical": "red", "fail": "red",
    "minor": "slate", "dismissed": "slate", "no coverage": "red", "not in report": "red",
    "waived": "violet", "deferred_to_question": "violet", "disputed": "violet",
}

THEME_CSS = r"""
:root{--ink:#0f172a;--ink2:#334155;--muted:#64748b;--line:#e2e8f0;--soft:#f8fafc;--bg:#f1f5f9;
 --card:#fff;--brand:#2563eb;--brand2:#1e3a8a;--navy:#0f172a;
 --green:#10b981;--amber:#f59e0b;--red:#ef4444;--blue:#3b82f6;--violet:#8b5cf6;--gray:#94a3b8;--slate:#64748b}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font:14.5px/1.55 Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;
 -webkit-font-smoothing:antialiased}
a{color:var(--brand);text-decoration:none}a:hover{text-decoration:underline}
code{font:12.5px/1.4 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;background:#eef2f7;border:1px solid #e2e8f0;
 border-radius:5px;padding:1px 5px;color:#0f172a}
pre{font:12.5px/1.55 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;background:#0f172a;color:#e2e8f0;
 border-radius:12px;padding:14px 16px;overflow:auto;margin:10px 0}
pre code{background:none;border:0;color:inherit;padding:0}

/* shell */
.shell{display:grid;grid-template-columns:240px minmax(0,1fr);min-height:100vh}
.side{background:linear-gradient(180deg,#0b1224 0%,#13204a 55%,#1e3a8a 100%);color:#cbd5e1;padding:22px 14px;
 position:sticky;top:0;height:100vh;overflow:auto}
.brand{display:flex;align-items:center;gap:10px;padding:0 10px 18px;margin-bottom:8px;border-bottom:1px solid rgba(255,255,255,.08)}
.logo{width:34px;height:34px;border-radius:10px;display:grid;place-items:center;font-weight:800;color:#fff;font-size:13px;
 background:linear-gradient(135deg,#60a5fa,#2563eb 60%,#7c3aed);box-shadow:0 6px 16px -6px rgba(37,99,235,.8)}
.brand b{color:#fff;font-size:15px;display:block;line-height:1.2}.brand span{font-size:12px;color:#94a3b8}
.navg{font-size:10.5px;letter-spacing:.12em;text-transform:uppercase;color:#64748b;font-weight:700;margin:16px 12px 6px}
.side a{display:flex;align-items:center;gap:10px;padding:8px 12px;border-radius:10px;color:#cbd5e1;font-size:14px;
 font-weight:500;text-decoration:none;margin:1px 0;transition:background .15s,color .15s}
.side a:hover{background:rgba(255,255,255,.06);color:#fff}
.side a.on{background:rgba(255,255,255,.12);color:#fff;box-shadow:inset 3px 0 0 #60a5fa}
.side a i{width:7px;height:7px;border-radius:50%;background:#475569;flex:none}
.side a.on i{background:#60a5fa}
.side a .n{margin-left:auto;background:#ef4444;color:#fff;border-radius:999px;font-size:11px;font-weight:700;padding:0 7px;line-height:18px}
.side .foot{margin:18px 12px 0;font-size:11.5px;color:#64748b;line-height:1.5}
.main{padding:28px 40px 72px;min-width:0}
.ph{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;margin:0 0 20px;flex-wrap:wrap}
.ph h1{margin:0;font-size:26px;letter-spacing:-.02em;font-weight:750}
.ph .sub{color:var(--muted);margin-top:3px;font-size:13.5px}
.crumb{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.1em;font-weight:700;margin-bottom:4px}
h2.sec{font-size:16px;margin:28px 0 12px;font-weight:700;display:flex;align-items:center;gap:10px}
h2.sec .count{font-size:12px;font-weight:700;color:var(--muted);background:#e2e8f0;border-radius:999px;padding:1px 9px}

/* cards, stats */
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px 20px;margin:0 0 16px;
 box-shadow:0 1px 2px rgba(15,23,42,.04),0 10px 30px -18px rgba(15,23,42,.18)}
.card.tight{padding:0;overflow:hidden}
.card.alert{border-color:#fecaca;box-shadow:inset 4px 0 0 var(--red),0 1px 2px rgba(15,23,42,.04)}
.card.warn{box-shadow:inset 4px 0 0 var(--amber),0 1px 2px rgba(15,23,42,.04)}
.card h3{margin:0 0 6px;font-size:15.5px}
.card-h{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:10px}
.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:18px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px 18px;
 box-shadow:0 1px 2px rgba(15,23,42,.04)}
.stat .k{font-size:11.5px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);font-weight:700}
.stat .v{font-size:26px;font-weight:750;margin-top:4px;letter-spacing:-.02em}
.stat .v small{font-size:14px;color:var(--muted);font-weight:600}
.stat .s{font-size:12.5px;color:var(--muted)}
.stat.alert{border-color:#fecaca;background:linear-gradient(180deg,#fff,#fef2f2)}.stat.alert .v{color:#dc2626}
.bar{height:8px;background:#e2e8f0;border-radius:999px;overflow:hidden;margin-top:8px;position:relative}
.bar > b{display:block;height:100%;border-radius:999px;background:linear-gradient(90deg,#34d399,#10b981)}
.bar > em{position:absolute;top:-3px;bottom:-3px;width:2px;background:#0f172a;opacity:.5}

/* chips */
.chip{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;font-weight:650;padding:2px 9px;border-radius:999px;
 white-space:nowrap;border:1px solid transparent;line-height:1.5;vertical-align:middle}
.chip.green{color:#047857;background:#ecfdf5;border-color:#a7f3d0}.chip.blue{color:#1d4ed8;background:#eff6ff;border-color:#bfdbfe}
.chip.amber{color:#b45309;background:#fffbeb;border-color:#fde68a}.chip.red{color:#b91c1c;background:#fef2f2;border-color:#fecaca}
.chip.gray{color:#475569;background:#f1f5f9;border-color:#e2e8f0}.chip.violet{color:#6d28d9;background:#f5f3ff;border-color:#ddd6fe}
.chip.slate{color:#334155;background:#f8fafc;border-color:#cbd5e1}
.chip.dot:before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12.5px}
.id{font:600 12px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;color:#1e3a8a;background:#eef2ff;border:1px solid #e0e7ff;
 border-radius:6px;padding:1px 6px;white-space:nowrap}
.src{font-size:11px;font-weight:600;border-radius:6px;padding:0 6px;margin:0 2px;white-space:nowrap;vertical-align:1px}
.src.s{color:#0369a1;background:#e0f2fe}.src.a{color:#047857;background:#d1fae5}.src.o{color:#b45309;background:#fef3c7}
.muted{color:var(--muted)}.small{font-size:12.5px}

/* stepper */
.steps{display:flex;gap:0;overflow-x:auto;padding:6px 2px 2px}
.step{flex:1 1 0;min-width:78px;text-align:center;position:relative;padding:0 4px}
.step:before{content:"";position:absolute;top:17px;left:-50%;right:50%;height:3px;background:#e2e8f0;z-index:0}
.step:first-child:before{display:none}
.step.done:before,.step.in_progress:before{background:linear-gradient(90deg,#10b981,#10b981)}
.step .o{width:36px;height:36px;border-radius:50%;margin:0 auto;display:grid;place-items:center;font-weight:750;font-size:13px;
 position:relative;z-index:1;background:#fff;border:2px solid #cbd5e1;color:#64748b}
.step.done .o{background:#10b981;border-color:#10b981;color:#fff}
.step.in_progress .o{background:#fff;border-color:#3b82f6;color:#1d4ed8;box-shadow:0 0 0 5px rgba(59,130,246,.15)}
.step.gate .o{border-color:#ef4444;color:#b91c1c;box-shadow:0 0 0 5px rgba(239,68,68,.15)}
.step .l{font-size:12.5px;font-weight:650;margin-top:7px;color:var(--ink2)}
.step .d{font-size:11.5px;color:var(--muted);min-height:16px}

/* tables */
.tw{overflow:auto;border:1px solid var(--line);border-radius:12px;background:#fff;margin:10px 0 16px;max-height:72vh}
table{border-collapse:separate;border-spacing:0;width:100%;font-size:13.5px}
th{position:sticky;top:0;z-index:1;background:#f8fafc;text-align:left;font-size:11.5px;letter-spacing:.06em;text-transform:uppercase;
 color:var(--muted);font-weight:700;padding:10px 12px;border-bottom:1px solid var(--line);white-space:normal;
 vertical-align:bottom;min-width:56px;line-height:1.3}
td{padding:9px 12px;border-bottom:1px solid #f1f5f9;vertical-align:top;color:var(--ink2)}
tr:last-child td{border-bottom:0}
tbody tr:nth-child(even) td{background:#fcfdfe}
tbody tr:hover td{background:#f5f8ff}
td.wide{min-width:200px;max-width:560px}
tr.cont td{border-top:0;padding-top:2px}tr.cont td:first-child{border-left:3px solid #e0e7ff}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}

/* documents */
.doc{display:grid;grid-template-columns:230px minmax(0,1fr);gap:22px;align-items:start}
.toc{position:sticky;top:20px;max-height:calc(100vh - 40px);overflow:auto;padding:14px 10px;background:#fff;border:1px solid var(--line);
 border-radius:14px}
.toc b{display:block;font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--muted);margin:0 8px 8px}
.toc a{display:block;color:var(--ink2);font-size:13px;padding:4px 8px;border-radius:7px;line-height:1.35}
.toc a:hover{background:#f1f5f9;text-decoration:none}.toc a.l3{padding-left:20px;font-size:12.5px;color:var(--muted)}
.prose{max-width:none}
.prose h2{font-size:21px;margin:30px 0 10px;letter-spacing:-.01em;padding-top:6px}
.prose h2:first-child{margin-top:0}
.prose h3{font-size:17px;margin:26px 0 8px;padding-bottom:6px;border-bottom:1px solid var(--line)}
.prose h4{font-size:15px;margin:20px 0 6px}.prose h5,.prose h6{font-size:14px;margin:16px 0 4px;color:var(--ink2)}
.prose p{margin:8px 0}.prose ul{margin:8px 0;padding-left:22px}.prose li{margin:3px 0}
.prose blockquote{margin:12px 0;padding:10px 14px;border-left:4px solid #93c5fd;background:#eff6ff;border-radius:0 10px 10px 0;color:#1e3a8a}
.prose hr{border:0;border-top:1px solid var(--line);margin:22px 0}
.filter{display:flex;gap:10px;align-items:center;margin:0 0 14px}
.filter input{max-width:340px}

/* forms */
input[type=text],input[type=password],textarea{width:100%;font:inherit;padding:9px 12px;border:1px solid #cbd5e1;border-radius:10px;background:#fff;
 transition:border-color .15s,box-shadow .15s}
input[type=text]:focus,input[type=password]:focus,textarea:focus{outline:0;border-color:#60a5fa;box-shadow:0 0 0 4px rgba(59,130,246,.15)}
label.f{display:block;font-size:12.5px;color:var(--muted);font-weight:600;margin:10px 0 4px}
.btn,button{display:inline-flex;align-items:center;gap:6px;font:600 13.5px/1 inherit;font-family:inherit;padding:10px 16px;border-radius:10px;
 border:1px solid transparent;cursor:pointer;background:linear-gradient(180deg,#3b82f6,#2563eb);color:#fff;
 box-shadow:0 1px 2px rgba(15,23,42,.1),0 6px 14px -8px rgba(37,99,235,.7);margin-top:10px}
button:hover{filter:brightness(1.05)}
button.secondary{background:#fff;color:var(--ink2);border-color:#cbd5e1;box-shadow:0 1px 2px rgba(15,23,42,.05)}
button.danger{background:linear-gradient(180deg,#f87171,#ef4444);box-shadow:0 6px 14px -8px rgba(239,68,68,.7)}
.actions{display:flex;gap:12px;flex-wrap:wrap;align-items:flex-start}
.actions form{flex:1;min-width:260px}
.opt{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;border:1px solid var(--line);border-radius:12px;margin:8px 0;cursor:pointer;
 transition:border-color .15s,background .15s}
.opt:hover{border-color:#93c5fd;background:#f8fbff}
.opt input{margin-top:3px;accent-color:#2563eb}
.opt:has(input:checked){border-color:#3b82f6;background:#eff6ff}
.opt .rec{margin-left:auto}
details{border:1px solid var(--line);border-radius:12px;padding:10px 14px;background:#fbfcfe;margin:10px 0}
details summary{cursor:pointer;font-weight:600;color:var(--ink2)}
.kv{display:grid;grid-template-columns:minmax(140px,max-content) 1fr;gap:6px 18px;font-size:13px;margin:10px 0}
.kv dt{color:var(--muted)}.kv dd{margin:0;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12.5px;word-break:break-word}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.empty{text-align:center;color:var(--muted);padding:34px 10px}
.empty b{display:block;color:var(--ink2);font-size:15px;margin-bottom:4px}

/* review / findings rows */
.note{display:grid;grid-template-columns:118px 1fr 1fr;gap:14px;padding:14px 18px;border-top:1px solid #f1f5f9}
.note:first-child{border-top:0}
.note .meta{display:flex;flex-direction:column;gap:6px;align-items:flex-start}
.note .what{color:var(--ink)}.note .sug{color:var(--muted);font-size:13px;margin-top:4px}
.note .ans{background:#f8fafc;border:1px solid var(--line);border-radius:10px;padding:8px 10px;font-size:13px}
.round{display:flex;align-items:center;gap:10px;padding:12px 18px;background:#f8fafc;border-bottom:1px solid var(--line);font-weight:650}
.banner{border-radius:18px;padding:22px 26px;color:#fff;margin-bottom:18px;
 background:radial-gradient(circle at 85% -20%,rgba(124,58,237,.55),transparent 55%),linear-gradient(120deg,#0f172a,#1e3a8a 65%,#2563eb)}
.banner h1{margin:0;font-size:26px;letter-spacing:-.02em}.banner .sub{opacity:.75;margin-top:4px;font-size:13.5px}
.banner .tags{display:flex;gap:8px;margin-top:12px;flex-wrap:wrap}
.banner .tags span{font-size:12px;background:rgba(255,255,255,.12);border:1px solid rgba(255,255,255,.2);border-radius:999px;padding:3px 10px}
@media (max-width:1100px){.stats{grid-template-columns:repeat(2,minmax(0,1fr))}.doc{grid-template-columns:1fr}.toc{position:static}
 .grid2{grid-template-columns:1fr}.note{grid-template-columns:1fr}}
@media (max-width:820px){.shell{grid-template-columns:1fr}.side{position:static;height:auto}.main{padding:20px}}

/* ---- readable: one friendly font, bigger text, calmer line spacing (for everyone, not only engineers) ---- */
:root{--read:"Segoe UI","Noto Sans","Helvetica Neue",Arial,system-ui,-apple-system,sans-serif}
body{font-family:var(--read);font-size:16px;line-height:1.65}
.small{font-size:14px}.muted{color:#56657a}
.ph h1{font-size:28px}.ph .sub{font-size:15px;line-height:1.5}
h2.sec{font-size:19px}
.card h3{font-size:17.5px}
.stat .k{font-size:12.5px}.stat .s{font-size:13.5px}
.chip{font-size:12.5px}
.side a{font-size:15px}.navg{font-size:11.5px}
.step .l{font-size:13.5px}.step .d{font-size:12.5px}
table{font-size:14.5px}th{font-size:12.5px}
.toc a{font-size:14px}.toc a.l3{font-size:13.5px}
.kv{font-size:14.5px}.kv dd{font-family:var(--read);font-size:14.5px}
label.f{font-size:14px}
.btn,button{font-size:15px}
.note .sug,.note .ans{font-size:14.5px}
.banner .sub{font-size:15px}.banner .tags span{font-size:13px}
.side .foot{font-size:12.5px}
abbr.gl{text-decoration:underline dotted #94a3b8;text-underline-offset:3px;cursor:help}
"""


def chip(text, kind=None, dot=False):
    import html
    k = kind or STATUS.get(str(text).lower(), "gray")
    return f"<span class='chip {k}{' dot' if dot else ''}'>{html.escape(str(text).replace('_', ' '))}</span>"
