"""Plain words for people who are not verification engineers: a glossary, what each step does,
what each page is for, and a one-paragraph "what is happening now" from the state.

Used by the dashboard (hover explanations, the Help page, the Progress summary).
"""

import html
import re

# term -> plain explanation (hover text and the Help page)
GLOSSARY = {
    "DUT": "Design Under Test: the hardware block we are checking.",
    "RTL": "The hardware design's source code. The team never sees it, so it checks only what the block does at its pins.",
    "spec": "The document that says what the block must do. Everything is checked against it.",
    "AL": "Attribute List: every rule the block must follow, one per row, each with how it will be measured.",
    "VP": "Verification Plan: how each rule in the AL will be tested: which tests, which checkers, which measurements.",
    "UVM": "The standard toolkit for building hardware test benches.",
    "agent": "A test-bench part that talks to one interface of the block: it sends inputs and/or watches outputs.",
    "sequence": "A recipe of inputs the test bench sends to the block.",
    "reference model": "A software model of the block that predicts what the block should output.",
    "RM": "Reference model: software that predicts what the block should output.",
    "scoreboard": "Compares what the block really did with what the reference model predicted, and flags differences.",
    "coverage": "A measurement of which situations the tests have really exercised. 100% means every planned case happened.",
    "covergroup": "A set of coverage measurements for one feature.",
    "SVA": "Assertions: small always-on rules (\"after X, Y within 2 cycles\") checked on every clock cycle.",
    "assertion": "A small always-on rule checked on every clock cycle.",
    "regression": "Running the whole test list, many times with different random seeds.",
    "seed": "The number that fixes a random test's choices, so a failure can be replayed exactly.",
    "gate": "A sign-off point: the team stops and waits for you to approve before going on.",
    "sign-off": "Your approval that a document is good enough to build on.",
    "escalation": "The team is stuck and needs a decision from a person.",
    "rule change": "An agent asks to change how the team works (a limit, a setting). You decide.",
    "TBD": "To be decided: the spec does not say yet.",
    "monitor": "The part of an agent that watches an interface and reports what happened.",
    "driver": "The part of an agent that drives inputs onto an interface.",
    "APB": "A simple bus used to read and write a block's registers.",
}
_ORDER = sorted(GLOSSARY, key=len, reverse=True)
_RE = re.compile(r"(?<![\w-])(" + "|".join(re.escape(t) for t in _ORDER) + r")(?![\w-])")

STAGE_PLAIN = {
    "spec": "Read the spec and list everything it leaves unclear.",
    "al": "Write every rule the block must follow (the Attribute List).",
    "vp": "Plan how each rule will be tested (the Verification Plan).",
    "env_skeleton": "Build the frame of the test bench.",
    "uvm_agents": "Build the parts that talk to each interface of the block.",
    "refmodel": "Write the software model that predicts the right outputs.",
    "sequences": "Write the input recipes for each test.",
    "coverage": "Add the measurements of what the tests exercised.",
    "sva": "Add the always-on rule checks (assertions).",
    "env_integrate": "Put it all together and make it compile.",
    "debug": "Run the tests; fix the test bench or report real design bugs.",
    "closure": "Run until every planned case is covered.",
}

NAV_HINT = {
    "/": "What is done, what is happening, what needs you",
    "/coverage": "How much is tested, and what is not covered yet",
    "/agents": "The team of agents and what each is doing now",
    "/doc?name=spec": "Our clean version of the spec",
    "/doc?name=al": "Every rule the block must follow",
    "/doc?name=vp": "How each rule will be tested",
    "/questions": "What the spec left unclear, and the answers",
    "/doc?name=spec_decisions_trace": "Where each answer is used in the AL",
    "/doc?name=decisions": "Your decisions so far",
    "/reviews": "Reviewers' notes and how they were handled",
    "/bugs": "Why tests fail: design bugs, and what the spec must decide",
    "/supervision": "The supervisor's checks on the team",
    "/rules": "How the team is allowed to work",
    "/runs": "Every agent run, time and cost",
    "/help": "How this works, in one minute, and what the words mean",
}


def explain_terms(text_html, seen=None):
    """Hover explanations on glossary terms in an HTML text part (no tags inside). Each term is
    marked once per page part (`seen` collects them)."""
    seen = seen if seen is not None else set()

    def sub(m):
        t = m.group(1)
        if t in seen:
            return t
        seen.add(t)
        return f"<abbr class='gl' title='{html.escape(GLOSSARY[t], quote=True)}'>{t}</abbr>"
    return _RE.sub(sub, text_html)


def glossary_html():
    rows = "".join(f"<div class='gl-row'><dt>{html.escape(t)}</dt><dd>{html.escape(GLOSSARY[t])}</dd></div>"
                   for t in sorted(GLOSSARY, key=str.lower))
    return f"<dl class='gloss'>{rows}</dl>"


def now_summary(project, state, stage_ids, stage_label):
    """[(icon, label, sentence)] for the "In plain words" card."""
    import runlock
    stages = state.d.get("stages", {})
    done = [s for s in stage_ids if stages.get(s, {}).get("status") == "done"
            and state.d.get("gates", {}).get(s) != "pending"]
    nxt = next((s for s in stage_ids if s not in done), None)
    out = [("✅", "Done", f"{len(done)} of {len(stage_ids)} steps finished and approved"
            + (f" — last: {stage_label.get(done[-1], done[-1])}." if done else "."))]
    lock, live, _ = runlock.status(project)
    lock = lock or {}
    if live and lock.get("state") == "running":
        who = lock.get("agent") or "the team"
        out.append(("⚙️", "Now", f"{who.replace('_', ' ')} is working on "
                    f"“{stage_label.get(nxt, nxt)}”: {STAGE_PLAIN.get(nxt, '')}"))
    elif live and lock.get("state") == "queued":
        out.append(("⏳", "Now", "The run is queued on the compute grid and starts when a slot is free."))
    elif live:
        out.append(("⏸️", "Now", "The team is paused, waiting for you (see below)."))
    else:
        out.append(("⏹️", "Now", "Nothing is running. Press “Start run” to let the team go on."))
    if nxt:
        out.append(("➡️", "Next", f"{stage_label.get(nxt, nxt)} — {STAGE_PLAIN.get(nxt, '')}"))
    gates = [g for g, s in state.d.get("gates", {}).items() if s == "pending"]
    open_q = [q for q in state.d.get("questions", []) if q.get("answer") is None]
    esc = [e for e in state.d.get("escalations", []) if e.get("status") == "open"]
    need = []
    if gates:
        need.append("approve the " + ", ".join(stage_label.get(g, g) for g in gates))
    if open_q:
        need.append(f"answer {len(open_q)} question(s)")
    if esc:
        need.append(f"decide {len(esc)} stuck item(s)")
    later = sum(1 for d in state.d.get("auto_decisions", []) if not d.get("seen"))
    out.append(("🙋", "From you", ("Please " + ", ".join(need) + ".") if need else
                "Nothing right now." + (f" The team decided {later} thing(s) alone; you will see them at "
                                        "the next sign-off." if later else "")))
    return out
