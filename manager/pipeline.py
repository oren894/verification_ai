"""The flow: which agent runs when, review loops, routing, gates.

Each step records its progress in the state before the next one starts, so
`run` can stop anywhere (gate, blocking question, escalation, error) and pick
up from the same point.
"""

import json
import os
import re
import time

import autocontinue
import runlock
from runner import AgentError, UsageLimit, run_agent
from supervisor import SupervisorStop


MANAGER_FILES = ("docs/spec_questions.md", "docs/spec_answers.md", "docs/decisions.md")


class Paused(Exception):
    """The run must stop until a human acts (see `vmanager.py status`)."""


class UsageGaveUp(Exception):
    """`run --wait`: the usage limit lasted longer than continue.max_wait_hours."""


# Set by `run --wait`: on a usage limit, wait for its reset and retry the same agent run.
USAGE_RETRY = {"on": False, "max_s": 48 * 3600, "sleep": time.sleep, "wait_s": autocontinue.usage_wait_s}


# id, author, author task key, reviewers, two-reviewer discussion
STAGES = [
    ("spec",          "spec_analyst",       "write_spec", ["spec_reviewer"], False),
    ("al",            "al_author",          "write_al",   ["al_reviewer_1", "al_reviewer_2"], True),
    ("vp",            "vp_author",          "write_vp",   ["vp_reviewer"], False),
    ("env_skeleton",  "environment_author", "skeleton",   ["environment_guide"], False),
    ("uvm_agents",    "uvm_agents_author",  "build",      [], False),
    ("refmodel",      "refmodel_author",    "build",      ["refmodel_reviewer"], False),
    ("sequences",     "sequences_author",   "build",      ["sequences_reviewer"], False),
    ("coverage",      "coverage_author",    "build",      ["coverage_reviewer"], False),
    ("sva",           "sva_author",         "build",      ["sva_reviewer"], False),
    ("env_integrate", "environment_author", "integrate",  ["environment_guide"], False),
    ("debug",         None, None, [], False),
    ("closure",       None, None, [], False),
]
STAGE_IDS = [s[0] for s in STAGES]

# Whose output each stage's author works from (drawn as hand-offs in the agents view).
STAGE_INPUTS = {
    "al": ["spec_analyst"],
    "vp": ["al_author"],
    "env_skeleton": ["vp_author"],
    "uvm_agents": ["vp_author", "environment_author"],
    "refmodel": ["vp_author", "environment_author"],
    "sequences": ["vp_author", "environment_author"],
    "coverage": ["al_author", "vp_author", "refmodel_author"],
    "sva": ["al_author", "vp_author"],
    "env_integrate": ["uvm_agents_author", "refmodel_author", "sequences_author",
                      "coverage_author", "sva_author"],
}

AUTHOR_TASKS = {
    "write_spec": "Task `write`: write the verification spec from the source documents and every "
                  "answer so far (see your role).",
    "write_al": "Write the Attribute List from the specification (see your role).",
    "write_vp": "Write the Verification Plan from the specification and the signed-off AL.",
    "skeleton": "Task `skeleton`: build the environment frame from the VP (see your role).",
    "integrate": "Task `integrate`: connect every component per the VP, complete list_full.f, "
                 "compile and run the smoke test.",
    "build": "Build your part of the environment exactly as the VP describes it, then compile.",
}


# ---------------------------------------------------------------------------
# Side outputs every answer may carry
# ---------------------------------------------------------------------------
def absorb(project, state, role_name, answer):
    for q in answer.get("spec_questions", []):
        q = dict(q, where=q.get("where") or q.get("spec_ref", ""))
        same = _duplicate(q, state.d["questions"])
        if same is not None:  # already asked (by anyone): never ask the engineer twice
            state.add_event("manager", role_name, "note",
                            f"question dropped, already asked as {same['id']}"
                            + (f" (answered: {str(same['answer'])[:80]})" if same.get("answer") is not None else ""),
                            ref=same["id"])
            continue
        item = state.add_question(role_name, q)
        if role_name in ("spec_analyst", "spec_reviewer") and self_answering(project):
            _record_self_answer(project, state, item, q["assumption"])
            continue
        ans = q.get("assumption") or q.get("recommended") or ((q.get("options") or [None])[0])
        if autonomous(project) and ans:
            # autonomy: the asking agent goes on with its own best answer; you see it at the sign-off
            _record_self_answer(project, state, item, ans, stage=_stage_of(state, role_name))
            auto_decide(project, state, _stage_of(state, role_name), "question",
                        f"{item['id']} ({role_name}): {q['question'][:160]} → {ans[:120]}",
                        "the asking agent's own answer; change it and what depends on it is redone",
                        ref=item["id"])
            continue
        state.add_event(role_name, "human", "question",
                        f"{item['id']}{' (BLOCKING)' if q['blocking'] else ''}: {q['question']}",
                        ref=item["id"])
    if answer.get("spec_questions"):
        write_questions_doc(project, state)
    for cr in answer.get("change_requests", []):
        item = state.add_change_request(role_name, cr)
        state.add_event(role_name, cr["owner_role"], "change_request",
                        f"{item['id']} {cr['file']}: {cr['request']}", ref=item["id"])
    for rc in answer.get("rule_change_requests", []):
        item = state.add_rule_change(role_name, rc)
        state.add_event(role_name, "human", "rule_change",
                        f"{item['id']} rule {rc['rule_id']}: {rc['proposed_change']}", ref=item["id"])
        if autonomous(project):
            item["deferred"] = True
            auto_decide(project, state, _stage_of(state, role_name), "rule_change",
                        f"{item['id']} ({role_name}) kept for the next sign-off: {rc['proposed_change'][:160]}",
                        "the team goes on with the current rules", ref=item["id"])
    state.save()


def _append(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a") as f:
        if new:
            f.write(f"# {os.path.splitext(os.path.basename(path))[0].replace('_', ' ').title()}\n\n")
        f.write(text + "\n")


def autonomous(project):
    return project.rule("autonomy").get("enabled", True)


def auto_decide(project, state, stage, kind, what, why, ref=None, details=None):
    """A decision the team took without the engineer: recorded, shown at the next sign-off."""
    lst = state.d.setdefault("auto_decisions", [])
    item = {"id": f"AD{len(lst) + 1}", "time": time.strftime("%Y-%m-%d %H:%M"), "stage": stage,
            "kind": kind, "what": what, "why": why, "ref": ref, "details": details, "seen": False}
    lst.append(item)
    state.add_event("manager", "human", "note", f"{item['id']} decided without you: {what}"[:300],
                    stage=str(stage).split(":")[0], ref=ref or item["id"])
    state.save()
    return item


def check_pause(state):
    blockers = state.blockers()
    if blockers:
        raise Paused("\n".join(blockers))


def escalate(project, state, stage_id, what, details):
    item = state.add_escalation(stage_id, what, details)
    state.add_event("manager", "human", "escalation", f"{item['id']}: {what}",
                    stage=stage_id.split(":")[0], ref=item["id"])
    path = project.vai_dir("escalations", f"{item['id']}.md")
    with open(path, "w") as f:
        f.write(f"# {item['id']} — {what}\n\nStage: {stage_id}\n\n```json\n"
                f"{json.dumps(details, indent=2)}\n```\n")
    state.save()
    try:      # the escalation reaches the engineer explained, as questions do
        clarify_questions(project, state)
    except Exception as e:  # never hide the escalation itself
        print(f"     (escalation not explained: {e})")
    raise Paused(f"{item['id']}: {what} (details: {path})")


def _run_with_usage_retry(project, state, role_name, task, kind, payload, label):
    """With `run --wait`, a usage limit does not fail the stage: wait for the reset, retry."""
    attempt, waited = 0, 0.0
    while True:
        try:
            return run_agent(project, state, role_name, task, kind, payload, label)
        except UsageLimit as e:
            if not USAGE_RETRY["on"]:
                raise
            attempt += 1
            wait = USAGE_RETRY["wait_s"](e.text, attempt)
            if waited + wait > USAGE_RETRY["max_s"]:
                raise UsageGaveUp(f"usage limit still reached after {waited / 3600:.1f} h of waiting "
                                  f"(continue.max_wait_hours): {e}")
            until = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + wait))
            print(f"[continue] usage limit reached in {role_name} [{label or kind}]; retrying the same "
                  f"step at {until} (wait {wait / 60:.0f} min, attempt {attempt})", flush=True)
            state.add_event("manager", role_name, "note", f"usage limit reached: retry at {until}",
                            stage=(label or kind).split(":")[0])
            state.save()
            runlock.update(state="waiting", since=runlock.now(), agent=None,
                           waiting_for=[f"usage limit reset (retry {role_name} at {until})"])
            USAGE_RETRY["sleep"](wait)
            waited += wait
            runlock.update(state="running", since=runlock.now(), waiting_for=[])


def call(project, state, role_name, task, kind, payload=None, label=""):
    retries = int(project.rule("autonomy").get("agent_retries", 1)) if autonomous(project) else 0
    attempt = 0
    while True:
        try:
            answer = _run_with_usage_retry(project, state, role_name, task, kind, payload, label)
            break
        except AgentError as e:
            if attempt < retries:
                attempt += 1
                state.add_event("manager", role_name, "note",
                                f"agent run failed ({str(e)[:160]}); retry {attempt} of {retries}",
                                stage=str(label or role_name).split(":")[0])
                state.save()
                continue
            escalate(project, state, label or role_name, f"agent run failed: {e}", {"role": role_name})
        except SupervisorStop as s:
            escalate(project, state, label or role_name,
                     f"supervisor {s.record['id']}: {s.record['summary']}", s.record)
    absorb(project, state, role_name, answer)
    if answer.get("spec_questions") or answer.get("rule_change_requests"):
        clarify_questions(project, state)
    return answer


# ---------------------------------------------------------------------------
# Change requests between owners
# ---------------------------------------------------------------------------
def drain_change_requests(project, state, stage_id):
    limit = project.rule("review").get("change_request_max_iterations", 10)
    for _ in range(limit):
        open_crs = [c for c in state.d["change_requests"] if c["status"] == "open"]
        if not open_crs:
            return
        check_pause(state)
        by_owner = {}
        for c in open_crs:
            if c["owner_role"] == "manager" or c["file"].replace("\\", "/").endswith(MANAGER_FILES):
                # Manager-kept docs: record the request where humans read it, no owner run.
                c["status"], c["detail"] = "done", "recorded in docs/spec_questions.md"
                write_questions_doc(project, state)
                state.save()
                continue
            owner = c["owner_role"]
            role = project.roles.get(owner)
            if role is None or role["access"] == "read" or not role["owns"]:
                c["status"] = "escalated"
                state.save()
                escalate(project, state, stage_id,
                         f"{c['id']} asks for a change no role can make ({owner}: {c['file']})", c)
            by_owner.setdefault(owner, []).append(c)
        if not by_owner:
            continue
        for owner, crs in by_owner.items():
            payload = [{"id": c["id"], "from_role": c["from_role"], "file": c["file"],
                        "request": c["request"], "reason": c["reason"]} for c in crs]
            answer = call(project, state, owner,
                          "Task `change_request`: other agents need changes in your files. "
                          "Do each one that is consistent with the spec and VP, or reject it with "
                          "the reason. Answer each by its id in note_responses. Compile after.",
                          "author", payload, label=f"{stage_id}:change_request")
            responses = {r["id"]: r for r in answer.get("note_responses", [])}
            for c in crs:
                r = responses.get(c["id"])
                c["status"] = "done" if r and r["action"] == "fixed" else \
                              "rejected" if r else "open"
                c["detail"] = r["detail"] if r else "no answer"
                state.add_event(owner, c["from_role"], "cr_answer",
                                f"{c['id']} {c['status']}: {c['detail']}", stage=stage_id, ref=c["id"])
            state.save()
    if any(c["status"] == "open" for c in state.d["change_requests"]):
        still = [c for c in state.d["change_requests"] if c["status"] == "open"]
        if autonomous(project):
            for c in still:
                c["status"], c["detail"] = "unresolved", "left open after the iteration limit"
            auto_decide(project, state, stage_id, "change_requests",
                        f"{len(still)} change request(s) left open after {limit} rounds: "
                        + ", ".join(c["id"] for c in still), "the owners did not agree; the stage goes on",
                        details=still)
            return
        escalate(project, state, stage_id, "change requests keep bouncing between owners", still)


# ---------------------------------------------------------------------------
# Review loop
# ---------------------------------------------------------------------------
def _renumber(notes, prefix):
    for i, n in enumerate(notes, 1):
        n["id"] = f"{prefix}.{i}"
    return notes


def discuss(project, state, stage_id, rnd, r1, r2, notes1, notes2):
    both = {"round": rnd, r1: notes1, r2: notes2}
    state.add_event(r2, r1, "notes", f"round {rnd}: my {len(notes2)} notes, to merge", stage=stage_id)
    merged = call(project, state, r1,
                  "Mode `merge`: produce one agreed list from both reviewers' notes.",
                  "merge", both, label=f"{stage_id}:merge")
    state.add_event(r1, r2, "merge", f"merged list: {len(merged['merged_notes'])} notes, "
                    f"{len(merged['dropped'])} dropped", stage=stage_id)
    conf = call(project, state, r2,
                "Mode `confirm`: do you agree with this merged list and what was dropped?",
                "confirm", {"merged": merged["merged_notes"], "dropped": merged["dropped"],
                            "your_notes": notes2, "other_notes": notes1},
                label=f"{stage_id}:confirm")
    state.add_event(r2, r1, "confirm", "agree" if conf["agree"] else
                    f"objects to {len(conf['objections'])} note(s)", stage=stage_id)
    if conf["agree"]:
        return merged["merged_notes"]
    merged = call(project, state, r1,
                  "Mode `merge`, second pass: the other reviewer objects. Revise the list.",
                  "merge", dict(both, previous_merge=merged, objections=conf["objections"]),
                  label=f"{stage_id}:merge2")
    conf = call(project, state, r2,
                "Mode `confirm`, final: do you agree with the revised list?",
                "confirm", {"merged": merged["merged_notes"], "dropped": merged["dropped"],
                            "your_notes": notes2, "other_notes": notes1},
                label=f"{stage_id}:confirm2")
    state.add_event(r2, r1, "confirm", "agree" if conf["agree"] else
                    f"still objects to {len(conf['objections'])} note(s): disputed notes go to the author",
                    stage=stage_id)
    final = list(merged["merged_notes"])
    if not conf["agree"]:
        originals = {n["id"]: n for n in notes1 + notes2}
        for o in conf["objections"]:
            if o["keep"] and o["id"] in originals and all(n["id"] != o["id"] for n in final):
                n = dict(originals[o["id"]])
                n["issue"] = f"[disputed: {r2} keeps it — {o['reason']}] " + n["issue"]
                final.append(n)
            elif not o["keep"]:
                for n in final:
                    if n["id"] == o["id"]:
                        n["issue"] = f"[disputed: {r2} disagrees — {o['reason']}] " + n["issue"]
    return final


# ---------------------------------------------------------------------------
# Every answered question must reach the AL
# ---------------------------------------------------------------------------
def spec_decisions(state):
    """Every answered question: what the AL must reflect (by its id)."""
    return [{"id": q["id"], "question": q["question"], "answer": q["answer"],
             "where": q.get("where") or q.get("spec_ref", ""),
             "decided_by": q["from_role"] if q.get("self_answered") else "engineer"}
            for q in state.d["questions"] if q.get("answer") is not None]


def question_trace(project, state):
    """{Q id: [AL IDs whose rows cite it]}; 'section' when cited outside an attribute's rows."""
    path = project.al_file()
    text = open(path).read() if os.path.exists(path) else ""
    trace, current = {}, None
    for line in text.splitlines():
        if line.lstrip().startswith("|"):
            first = line.strip().strip("|").split("|")[0].strip()
            if re.match(r"^[A-Z][A-Z0-9_]*-\d+\S*$", first):
                current = first          # an attribute row
            elif first:
                current = None           # a header, a separator or another table
        else:                            # an empty first cell keeps the attribute (coverage row)
            current = None
        for qid in re.findall(r"\bQ\d+\b", line):
            where = trace.setdefault(qid, [])
            if (current or "section") not in where:
                where.append(current or "section")
    return trace


def _cited_in_files(paths_or_dirs, exts=(".sv", ".svh", ".md")):
    """Q ids cited anywhere in these files (directories walked)."""
    found = set()
    for top in paths_or_dirs:
        files = [top] if os.path.isfile(top) else [
            os.path.join(d, f) for d, _, fs in os.walk(top) for f in fs if f.endswith(exts)]
        for f in files:
            try:
                found.update(re.findall(r"\bQ\d+\b", open(f, errors="replace").read()))
            except OSError:
                pass
    return found


def _model_dirs(project):
    return [project.path("sv", "components", "reference_model"), project.path("sv", "items", "output_item"),
            project.path("sv", "components", "scoreboard")]


def _decision_note(stage_id, rnd, d, where, suggestion):
    return {"id": f"{stage_id}-q{rnd}-{d['id']}", "severity": "major", "location": f"{where}, decision {d['id']}",
            "issue": f"{d['id']} is answered but {where} does not cite it. Question: {d['question']} "
                     f"Answer: {d['answer']}",
            "spec_ref": d["id"], "suggestion": suggestion}


def al_question_notes(project, state, rnd):
    """Every answered question must be an attribute: cited on an attribute row or its coverage rows."""
    write_question_trace(project, state)
    trace = question_trace(project, state)
    return [_decision_note("al", rnd, d, "no AL attribute",
                           f"Write {d['id']} as an attribute (or into the attribute it changes) that says what "
                           f"the answer defines, cite {d['id']} in its Notes / Assumptions or Spec ref, and add a "
                           f"coverage row `(expected: …)` with the exact behaviour, so the scoreboard compares "
                           f"the DUT with the reference model on it. A mention outside an attribute row does "
                           f"not count.")
            for d in spec_decisions(state)
            if not [w for w in trace.get(d["id"], []) if w != "section"]]


def vp_question_notes(project, state, rnd):
    cited = _cited_in_files([project.vp_file()])
    write_question_trace(project, state)
    return [_decision_note("vp", rnd, d, "the VP",
                           f"Trace {d['id']} in the VP: the reference-model behaviour it defines, the scoreboard "
                           f"compare that checks it, the stimulus and test that reach it (cite {d['id']}).")
            for d in spec_decisions(state) if d["id"] not in cited]


def refmodel_question_notes(project, state, rnd):
    cited = _cited_in_files(_model_dirs(project))
    write_question_trace(project, state)
    return [_decision_note("refmodel", rnd, d, "the reference model",
                           f"Implement {d['id']} in the model exactly as answered, with a comment "
                           f"`// {d['id']}: …` at that place, and make sure the scoreboard compares the "
                           f"output it affects.")
            for d in spec_decisions(state) if d["id"] not in cited]


def write_question_trace(project, state):
    """docs/spec_decisions_trace.md: every answered question and where the AL, VP and model check it."""
    trace = question_trace(project, state)
    in_vp = _cited_in_files([project.vp_file()]) if os.path.exists(project.vp_file()) else set()
    in_model = _cited_in_files(_model_dirs(project))
    lines = ["# Spec decisions: AL, VP and reference model", "",
             "Written by the manager: every answered question, who decided it, the AL attributes that "
             "check it, and whether the VP and the reference model (with its scoreboard compare) follow "
             "it.", "", "| Q | Decided by | Answer | AL attributes | VP | Model |", "|---|---|---|---|---|---|"]
    for d in spec_decisions(state):
        attrs = [w for w in trace.get(d["id"], []) if w != "section"]
        ans = str(d["answer"]).replace("|", "/").replace("\n", " ")[:160]
        lines.append(f"| {d['id']} | {d['decided_by']} | {ans} | {', '.join(attrs) or '**missing**'} | "
                     f"{'yes' if d['id'] in in_vp else '—'} | {'yes' if d['id'] in in_model else '—'} |")
    with open(project.path("docs", "spec_decisions_trace.md"), "w") as f:
        f.write("\n".join(lines) + "\n")


MANAGER_CHECKS = {"al": al_question_notes, "vp": vp_question_notes, "refmodel": refmodel_question_notes}
AUTHOR_PAYLOADS = {sid: (lambda project, state: {"spec_decisions": spec_decisions(state)})
                   for sid in MANAGER_CHECKS}


def review_stage(project, state, stage_id, author, author_task, reviewers, two_way):
    st = state.stage(stage_id)
    max_rounds = project.rule("review").get("max_rounds", 3)

    if not st.get("authored"):
        st["status"] = "in_progress"
        for src in STAGE_INPUTS.get(stage_id, []):
            state.add_event(src, author, "input", f"{stage_id}: works from {src}'s output",
                            stage=stage_id)
        payload = AUTHOR_PAYLOADS[stage_id](project, state) if stage_id in AUTHOR_PAYLOADS else None
        call(project, state, author, AUTHOR_TASKS[author_task], "author", payload, label=stage_id)
        for r in reviewers:
            state.add_event(author, r, "handoff", f"{stage_id} ready for review", stage=stage_id)
        st["authored"] = True
        st.setdefault("round", 0)
        st.setdefault("history", [])
        state.save()
        drain_change_requests(project, state, stage_id)
        check_pause(state)

    human = st.pop("human_notes", None)
    if human:
        state.add_event("human", author, "notes", "; ".join(n["issue"] for n in human)[:300],
                        stage=stage_id)
        answer = call(project, state, author,
                      "A human reviewed your work. Address these notes; answer each by id.",
                      "author", {"notes": human}, label=f"{stage_id}:human_notes")
        st["history"].append({"round": "human", "notes": human,
                              "responses": answer.get("note_responses", [])})
        st["round"] = 0
        state.save()
        drain_change_requests(project, state, stage_id)

    if not reviewers:
        st["status"] = "done"
        state.save()
        return

    # Rounds of fixes allowed; the review after the last fix decides approve or escalate.
    while True:
        check_pause(state)
        rnd = st["round"] + 1
        last = st["history"][-1] if st["history"] else None
        per_reviewer = []
        for i, r in enumerate(reviewers, 1):
            payload = {"round": rnd,
                       "previous_notes": last["notes"] if last else [],
                       "author_responses": last["responses"] if last else []}
            task = ("Mode `review`: review the current artifact (see your role). Send every note now, "
                    "all severities in one list: later rounds only check these notes and accept new ones "
                    "only if they are blockers or major." if rnd == 1 else
                    f"Mode `review`, round {rnd}: check each previous note against the files and set "
                    "`previous_notes`. Do not review the whole artifact again from scratch: add a new "
                    "note only if it is a blocker or major, or the author's fixes introduced it. "
                    "Approve when no blocker or major note is left.")
            answer = call(project, state, r, task, "review", payload, label=f"{stage_id}:review{rnd}")
            notes = _renumber(answer.get("notes", []), f"{stage_id}-r{rnd}-{i}")
            per_reviewer.append((r, answer, notes))
            if not (two_way and len(reviewers) == 2) or answer["verdict"] == "approve":
                state.add_event(r, author, "approve" if answer["verdict"] == "approve" else "notes",
                                f"round {rnd}: {answer['verdict']}, {len(notes)} note(s)",
                                stage=stage_id, count=max(1, len(notes)))

        checks = MANAGER_CHECKS[stage_id](project, state, rnd) if stage_id in MANAGER_CHECKS else []
        if checks:
            state.add_event("manager", author, "notes",
                            f"round {rnd}: {len(checks)} answered question(s) not followed yet: "
                            + ", ".join(n["spec_ref"] for n in checks[:12])
                            + (" …" if len(checks) > 12 else ""), stage=stage_id, count=len(checks))
        if all(a["verdict"] == "approve" for _, a, _ in per_reviewer) and not checks:
            leftovers = [n for _, _, ns in per_reviewer for n in ns]
            if leftovers:
                call(project, state, author,
                     "Reviewers approved. These are optional minor notes: apply what is right.",
                     "author", {"notes": leftovers}, label=f"{stage_id}:optional")
            st["status"] = "done"
            state.save()
            return

        pair = two_way and len(per_reviewer) == 2 and any(ns for _, _, ns in per_reviewer)
        if pair:
            notes = discuss(project, state, stage_id, rnd, per_reviewer[0][0],
                            per_reviewer[1][0], per_reviewer[0][2], per_reviewer[1][2])
        else:
            notes = [n for _, _, ns in per_reviewer for n in ns]
        notes = notes + checks

        if st["round"] >= max_rounds and all(n.get("severity") == "minor" for n in notes):
            # Only minor notes left at the limit: the author applies what is right, the stage ends.
            call(project, state, author,
                 "Last review round: only minor notes are left. Apply what is right; answer each by id.",
                 "author", {"notes": notes}, label=f"{stage_id}:optional")
            state.add_event("manager", author, "note",
                            f"review limit reached with {len(notes)} minor note(s) only: stage done",
                            stage=stage_id)
            st["status"] = "done"
            state.save()
            return
        if st["round"] >= max_rounds and autonomous(project):
            # autonomy: one last round, then the stage goes on with what is left written down
            call(project, state, author,
                 "Last review round: the review limit is reached. Fix every note you agree with; "
                 "answer each by id (fixed, or rejected with the reason).",
                 "author", {"notes": notes}, label=f"{stage_id}:last")
            st["open_notes"] = notes
            st["status"] = "done"
            auto_decide(project, state, stage_id, "review_limit",
                        f"{stage_id}: review limit ({max_rounds} rounds) reached; went on after a last fix "
                        f"round with {len(notes)} note(s) recorded as open",
                        "the reviewers and the author did not converge", details=notes)
            state.save()
            return
        if st["round"] >= max_rounds:
            escalate(project, state, stage_id,
                     f"review still requests changes after {max_rounds} fix rounds",
                     {"open_notes": notes, "history": st["history"][-1:]})

        if pair:
            state.add_event(per_reviewer[0][0], author, "notes",
                            f"round {rnd}: agreed list of {len(notes)} note(s) from both reviewers",
                            stage=stage_id, count=max(1, len(notes)))
        answer = call(project, state, author,
                      "Reviewers sent notes. Address each one in your files and answer each by id.",
                      "author", {"round": rnd, "notes": notes}, label=f"{stage_id}:fix{rnd}")
        acts = [r["action"] for r in answer.get("note_responses", [])]
        for r in reviewers:
            state.add_event(author, r, "answers",
                            f"round {rnd}: fixed {acts.count('fixed')}, rejected "
                            f"{acts.count('rejected')}, to questions {acts.count('deferred_to_question')}",
                            stage=stage_id)
        st["history"].append({"round": rnd, "notes": notes,
                              "responses": answer.get("note_responses", [])})
        st["round"] = rnd
        state.save()
        drain_change_requests(project, state, stage_id)


# ---------------------------------------------------------------------------
# Spec analysis: find the holes, ask the human, write our own spec
# ---------------------------------------------------------------------------
ANALYZE_TASKS = {
    "sweep": ("Task `analyze`, mode `sweep` (round {rnd}): read every source document completely and "
              "return ALL the gaps you find in one list, the most severe first (up to `max_gaps`). "
              "The manager shows them to the engineer in batches; you are not called again for the "
              "rest. Write the first version of the verification spec, every gap as an open item."),
    "followup": ("Task `analyze`, mode `followup` (round {rnd}): apply every answer to the verification "
                 "spec. Return only NEW gaps that the answers opened (a consequence, a contradiction "
                 "between answers, a value an answer left out), each naming the answer it comes from "
                 "in `where`. Do not sweep the documents again, do not ask again anything in "
                 "`known_questions`. No new gaps is the expected, good result."),
    "apply": ("Task `analyze`, mode `apply` (round {rnd}): apply every answer to the verification spec "
              "and update the decisions log and the open items. Ask nothing: return no gaps; a hole "
              "you still see goes into the open items with your recommendation."),
}
SELF_ANSWER_TASK = (" Self-answer mode (rule spec_analysis.self_answer): nobody answers your questions "
                    "but you. For every gap, `recommended` IS the answer the team will build on: write "
                    "it as a complete decision (the chosen option, with any value it needs) followed by "
                    "\"because …\" with your reason (see your role: deciding gaps yourself). Every later "
                    "agent and the AL follow these answers.")
SEVERITY_ORDER = {"critical": 0, "major": 1, "minor": 2}


def _norm(text):
    return re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()).split()


def _duplicate(gap, known):
    """The earlier question (or queued gap) this one asks again, or None.

    Conservative on purpose: similar wording about different fields or signals is not a
    duplicate, so only the same text, or nearly the same text at the same place, counts.
    """
    import difflib
    words = " ".join(_norm(gap.get("question")))
    where = (gap.get("where") or "").strip().lower()
    for k in known:
        other = " ".join(_norm(k.get("question")))
        if words == other:
            return k
        if (k.get("where") or "").strip().lower() == where \
                and difflib.SequenceMatcher(None, words, other).ratio() > 0.95:
            return k
    return None


# ---------------------------------------------------------------------------
# Questions in plain words: the question_writer explains each one to the engineer
# ---------------------------------------------------------------------------
CLARIFY_TASK = ("Task `clarify`: rewrite each of these questions for the engineer, so it can be "
                "understood and answered without opening the spec (see your role). Explain; never "
                "answer and never change what a question asks.")
_CLARIFY_FIELDS = ("id", "from_role", "question", "where", "spec_ref", "issue", "why", "options",
                   "recommended", "assumption", "severity", "category", "blocking")


def _clear_from(q, c, project=None):
    """Take the writer's explanation; the options keep the original order and meaning."""
    if "proposed_change" in q or "what" in q:      # a rule change or an escalation: options as given
        st = c.get("setting") or {}
        ok = (project is not None and st.get("rule_id") in project.cfg["rules"] and st.get("key")
              and st.get("key") not in ("enabled", "kind", "about", "file"))
        k = c.get("recommended_option") or 0
        opts = c.get("options") or []
        return {"title": c.get("title", ""), "plain_question": c.get("plain_question", ""),
                "background": c.get("background", ""), "spec_quote": c.get("spec_quote", ""),
                "example": c.get("example", ""), "why_it_matters": c.get("why_it_matters", ""),
                "options": opts, "recommended_option": k if 1 <= k <= len(opts) else 0,
                "recommendation_reason": c.get("recommendation_reason", ""),
                "terms": c.get("terms") or [], "how_to_apply": c.get("how_to_apply", ""),
                "setting": {"rule_id": st["rule_id"], "key": st["key"], "value": st.get("value", "")} if ok else None}
    orig = list(q.get("options") or [])
    opts = c.get("options") or []
    if orig and len(opts) < len(orig):  # not one entry per option: keep the explanation, not the options
        opts = []
    if not orig and opts:
        q["options"] = [o["text"] for o in opts]
    elif len(opts) > len(orig):
        q["options"] = orig + [o["text"] for o in opts[len(orig):]]
    k = c.get("recommended_option") or 0
    if q.get("recommended") and q.get("options"):
        hit = [i for i, o in enumerate(q["options"], 1)
               if o == q["recommended"] or q["recommended"].startswith(o) or o in q["recommended"]]
        k = hit[0] if hit else k
    elif q.get("options") and 1 <= k <= len(q["options"]):
        q["recommended"] = q["options"][k - 1]
    return {"title": c.get("title", ""), "plain_question": c.get("plain_question", ""),
            "background": c.get("background", ""), "spec_quote": c.get("spec_quote", ""),
            "example": c.get("example", ""), "why_it_matters": c.get("why_it_matters", ""),
            "options": opts, "recommended_option": k if 1 <= k <= len(q.get("options") or []) else 0,
            "recommendation_reason": c.get("recommendation_reason", ""),
            "terms": c.get("terms") or [], "maybe_answered_in_spec": c.get("maybe_answered_in_spec", "")}


def needs_explaining(project, state):
    rule = project.cfg["rules"].get("question_writer", {})
    return rule.get("enabled", True) and bool(_to_explain(project, state, rule))


def _to_explain(project, state, rule):
    """Everything that will reach the engineer and has no explanation yet."""
    fresh = lambda x: not x.get("clear") and not x.get("clear_failed")  # noqa: E731
    qs = [q for q in state.d["questions"] if fresh(q)
          and (q["answer"] is None or (q.get("self_answered") and rule.get("include_self_answered", True)))]
    rcs = [r for r in state.d["rule_changes"] if r["status"] == "pending" and fresh(r)]
    escs = [e for e in state.d["escalations"] if e["status"] == "open" and fresh(e)]
    return qs + rcs + escs


def _explain_item(project, item):
    if "proposed_change" in item:
        return {"kind": "rule_change", "id": item["id"], "from_role": item["from_role"],
                "rule_id": item["rule_id"], "proposed_change": item["proposed_change"],
                "reason": item["reason"], "current_rule": project.cfg["rules"].get(item["rule_id"]),
                "known_rules": sorted(project.cfg["rules"])}
    if "what" in item:
        return {"kind": "escalation", "id": item["id"], "stage": item["stage"], "what": item["what"],
                "details": json.dumps(item.get("details"), indent=1)[:8000]}
    return dict({k: item.get(k) for k in _CLARIFY_FIELDS}, kind="question",
                **({"answered_by_agent": item["answer"]} if item.get("self_answered") else {}))


def clarify_questions(project, state):
    """Every question, rule change request and escalation that will reach the engineer, explained
    by the question_writer first."""
    rule = project.cfg["rules"].get("question_writer", {})
    if not rule.get("enabled", True) or "question_writer" not in project.roles:
        write_questions_doc(project, state)
        return
    todo = _to_explain(project, state, rule)
    size = max(1, int(rule.get("batch_size", 12)))
    for i in range(0, len(todo), size):
        part = todo[i:i + size]
        payload = {"language": rule.get("language", "English"),
                   "questions": [_explain_item(project, q) for q in part]}
        state.add_event("manager", "question_writer", "input",
                        f"{len(part)} item(s) to explain: {', '.join(q['id'] for q in part)}")
        try:
            answer = _run_with_usage_retry(project, state, "question_writer", CLARIFY_TASK, "clarify",
                                           payload, f"clarify:{part[0]['id']}")
        except (AgentError, SupervisorStop) as e:   # never stop the run: the original stays
            for q in part:
                q["clear_failed"] = str(e)[:200]
            state.add_event("manager", "human", "note",
                            f"question_writer failed, questions shown as asked: {str(e)[:150]}")
            state.save()
            continue
        by_id = {c.get("id"): c for c in answer.get("questions", [])}
        for q in part:
            c = by_id.get(q["id"])
            if not c or not c.get("plain_question"):
                q["clear_failed"] = "no explanation returned"
                continue
            q["clear"] = _clear_from(q, c, project)
            state.add_event("question_writer", "human", "question",
                            f"{q['id']} in plain words: {q['clear']['title'] or q['clear']['plain_question']}",
                            ref=q["id"])
        state.save()
    write_questions_doc(project, state)


def _md(text):
    return str(text or "").replace("\n", " ").strip()


def write_questions_doc(project, state):
    """docs/spec_questions.md, rewritten from the state: plain words first, the original under it."""
    lines = ["# Spec questions", "",
             "Every question the agents asked. Each one first in plain words (written by the "
             "question_writer), then the original as the agent asked it.", ""]
    for q in state.d["questions"]:
        c = q.get("clear") or {}
        if q["answer"] is None:
            status = "**waits for you**" + (" (blocking)" if q.get("blocking") else "")
        elif q.get("self_answered"):
            status = f"decided by {q['from_role']}, not yet confirmed by you"
        else:
            status = "answered by you"
        lines += [f"## {q['id']} — {_md(c.get('title') or q['question'])[:120]}", "",
                  f"*{status} · asked by {q['from_role']}"
                  + (f" · {q['severity']}" if q.get("severity") else "") + "*", ""]
        if c:
            lines += [f"**In plain words:** {_md(c['plain_question'])}", ""]
            if c.get("background"):
                lines += [f"**Background:** {_md(c['background'])}", ""]
            if c.get("spec_quote"):
                lines += [f"> {_md(c['spec_quote'])}", ""]
            if c.get("example"):
                lines += [f"**Example:** {_md(c['example'])}", ""]
            if c.get("why_it_matters"):
                lines += [f"**Why it matters:** {_md(c['why_it_matters'])}", ""]
        opts = q.get("options") or []
        if opts:
            lines.append("**Options:**")
            lines.append("")
            explained = c.get("options") or []
            for i, o in enumerate(opts, 1):
                e = explained[i - 1] if i - 1 < len(explained) else None
                rec = " **(recommended)**" if c.get("recommended_option") == i or (
                    not c and q.get("recommended") == o) else ""
                if e:
                    lines.append(f"{i}. **{_md(e['text'])}**{rec} — {_md(e['meaning'])} "
                                 f"*For verification:* {_md(e['consequence'])}")
                else:
                    lines.append(f"{i}. {_md(o)}{rec}")
            lines.append("")
        if c.get("recommendation_reason"):
            lines += [f"**Recommendation:** {_md(c['recommendation_reason'])}", ""]
        elif q.get("recommended") and not opts:
            lines += [f"**Recommendation:** {_md(q['recommended'])}", ""]
        if c.get("maybe_answered_in_spec"):
            lines += [f"**The spec may already answer it:** {_md(c['maybe_answered_in_spec'])}", ""]
        if c.get("terms"):
            lines += ["**Terms:** " + "; ".join(f"`{_md(t['term'])}`: {_md(t['meaning'])}" for t in c["terms"]), ""]
        if q["answer"] is not None:
            lines += [f"**Answer:** {_md(q['answer'])}", ""]
        else:
            lines += [f"Answer: `vmanager.py answer {q['id']} <option number | ok | your text>`", ""]
        lines += [f"Original question ({q['from_role']}): {_md(q['question'])}"
                  + (f" — where: {_md(q.get('where') or q.get('spec_ref'))}" if (q.get('where') or q.get('spec_ref')) else "")
                  + (f" — gap: {_md(q['issue'])}" if q.get("issue") else "")
                  + (f" — working assumption: {_md(q['assumption'])}" if q.get("assumption") and not opts else ""), ""]
    notes = [c for c in state.d["change_requests"] if c.get("detail") == "recorded in docs/spec_questions.md"]
    if notes:
        lines += ["## Notes from agents", ""]
        lines += [f"- {c['id']} from {c['from_role']} on {c['file']}: {_md(c['request'])} "
                  f"(reason: {_md(c.get('reason'))})" for c in notes]
        lines.append("")
    os.makedirs(project.path("docs"), exist_ok=True)
    with open(project.path("docs", "spec_questions.md"), "w") as f:
        f.write("\n".join(lines))


def _ask_gap(project, state, g, blocking):
    q = state.add_question("spec_analyst", {
        "question": g["question"], "spec_ref": g["where"], "where": g["where"],
        "assumption": g["recommended"], "blocking": g["severity"] in blocking,
        "category": g["category"], "severity": g["severity"], "issue": g["issue"],
        "why": g["why_it_matters"], "options": g["options"],
        "recommended": g["recommended"]})
    state.add_event("spec_analyst", "human", "question",
                    f"{q['id']} ({g['severity']}): {g['question']}", stage="spec", ref=q["id"])


def self_answering(project):
    rule = project.rule("spec_analysis")
    return rule.get("enabled", True) and rule.get("self_answer", False)


def _stage_of(state, role_name):
    """The stage in progress (for the record of a decision)."""
    for sid, st in state.d.get("stages", {}).items():
        if st.get("status") == "in_progress":
            return sid
    return role_name


def _record_self_answer(project, state, q, answer, reason="", stage="spec"):
    """The question is answered by the agent itself: written down, never waits for the engineer."""
    q["answer"] = answer
    q["self_answered"] = True
    q["blocking"] = False
    q["answered_by"] = q["from_role"]
    _append(project.path("docs", "spec_answers.md"),
            f"## {q['id']} (decided by {q['from_role']}, not yet confirmed by you)\n\n"
            f"- Question: {q['question']}\n- Spec ref: {q.get('spec_ref') or q.get('where', '')}\n"
            f"- **Answer:** {answer}\n" + (f"- Reason: {reason}\n" if reason else ""))
    state.add_event(q["from_role"], q["from_role"], "answer",
                    f"{q['id']} answered by itself: {answer}"[:300], stage=stage, ref=q["id"])


def _self_answer_gap(project, state, g):
    q = state.add_question("spec_analyst", {
        "question": g["question"], "spec_ref": g["where"], "where": g["where"],
        "assumption": g["recommended"], "blocking": False,
        "category": g["category"], "severity": g["severity"], "issue": g["issue"],
        "why": g["why_it_matters"], "options": g["options"],
        "recommended": g["recommended"]})
    _record_self_answer(project, state, q, g["recommended"])


def _migrate_spec_stage(state, st):
    """Projects stopped by the old round limit: its escalation fired on questions the engineer had
    not seen yet. Withdraw it, and let the open questions be answered like any other."""
    if not st.get("analysis_done") or st.get("analysis_v2"):
        return
    st["analysis_v2"] = True
    for e in state.d["escalations"]:
        if e["status"] == "open" and e["stage"] == "spec" and "analysis rounds" in e["what"]:
            e["status"] = "resolved"
            e["decision"] = "withdrawn by the manager: the open questions are now asked normally"
            st["analysis_done"] = False
            st["converged"] = True
            state.add_event("manager", "human", "note",
                            f"{e['id']} withdrawn: answer the open spec questions instead", stage="spec",
                            ref=e["id"])


def spec_stage(project, state):
    """Gap analysis, then the spec is reviewed like any artifact.

    Round 1 sweeps the documents once and returns every gap; the manager asks them in batches
    (no agent call between batches). Later rounds only apply the answers and return the gaps the
    answers opened; the analysis ends when such a round finds nothing blocking. After
    `max_rounds` question rounds a last `apply` round asks nothing more. Returns False when the
    stage is skipped (rule off, or an older project already past it).
    """
    st = state.stage("spec")
    rule = project.rule("spec_analysis")
    if not rule.get("enabled", True) or state.d["stages"].get("al", {}).get("status") == "done":
        st["status"] = "done"
        st["skipped"] = True
        state.save()
        print("   spec analysis skipped (rule spec_analysis off, or the AL already exists)")
        return False
    st["status"] = "in_progress"
    _migrate_spec_stage(state, st)
    st["analysis_v2"] = True
    max_rounds = int(rule.get("max_rounds", 4))
    batch = int(rule.get("max_questions_per_round", 15))
    blocking = set(rule.get("blocking_severities", ["critical", "major"]))
    queue = st.setdefault("gap_queue", [])
    self_answer = self_answering(project)
    if self_answer and queue:  # switched on with gaps still queued: decide them now
        for g in queue:
            _self_answer_gap(project, state, g)
        del queue[:]
    if self_answer:
        for q in state.d["questions"]:
            if q["from_role"] in ("spec_analyst", "spec_reviewer") and q["answer"] is None:
                _record_self_answer(project, state, q, q.get("recommended") or q.get("assumption") or "")
        state.save()
    while not st.get("analysis_done"):
        check_pause(state)  # unanswered blocking questions stop here until you answer
        mine = [q for q in state.d["questions"] if q["from_role"] == "spec_analyst"]
        if queue:  # the next batch of gaps already found: no agent call needed
            for g in queue[:batch]:
                _ask_gap(project, state, g, blocking)
            del queue[:batch]
            clarify_questions(project, state)
            if queue:
                state.add_event("manager", "human", "note",
                                f"{len(queue)} more spec question(s) queued for the next batch", stage="spec")
            state.save()
            continue
        answered = sum(1 for q in mine if q["answer"] is not None)
        if st.get("converged") and answered == st.get("answered_at_last_call", -1):
            st["analysis_done"] = True
            break
        rnd = st.get("analysis_round", 0) + 1
        mode = "apply" if st.get("converged") or rnd > max_rounds else ("sweep" if rnd == 1 else "followup")
        payload = {
            "round": rnd, "mode": mode,
            "max_gaps": int(rule.get("max_gaps", 80)) if mode == "sweep" else batch,
            "answered": [{k: q.get(k) for k in ("id", "question", "category", "where", "answer")}
                         for q in mine if q["answer"] is not None],
            "still_open": [{k: q.get(k) for k in ("id", "question", "severity", "where", "recommended")}
                           for q in mine if q["answer"] is None],
            "known_questions": [{k: q.get(k) for k in ("id", "question", "where")} for q in mine],
        }
        task = ANALYZE_TASKS[mode].format(rnd=rnd) + (SELF_ANSWER_TASK if self_answer and mode != "apply" else "")
        answer = call(project, state, "spec_analyst", task, "analyze",
                      payload, label=f"spec:{mode}{rnd}")
        st["analysis_round"] = rnd
        st["answered_at_last_call"] = answered
        gaps, dropped = [], 0
        for g in answer.get("gaps", []):
            if mode == "apply" or _duplicate(g, mine + gaps) is not None:
                dropped += 1
            else:
                gaps.append(g)
        gaps.sort(key=lambda g: SEVERITY_ORDER.get(g["severity"], 3))
        new_blocking = sum(1 for g in gaps if g["severity"] in blocking)
        if self_answer:  # the analyst decides every gap itself; nothing waits for the engineer
            for g in gaps:
                _self_answer_gap(project, state, g)
            if gaps:
                clarify_questions(project, state)
                state.add_event("manager", "human", "note",
                                f"round {rnd}: {len(gaps)} question(s) answered by the spec_analyst "
                                f"itself (docs/spec_answers.md); change any with vmanager.py answer",
                                stage="spec")
            new_blocking = len(gaps)  # any new answer gets one more round to apply it
        else:
            queue.extend(gaps)
        st.setdefault("analysis", []).append({"round": rnd, "mode": mode, "new_questions": len(gaps),
                                              "new_blocking": new_blocking, "dropped": dropped,
                                              "summary": answer.get("summary", ""),
                                              "coverage": answer.get("coverage_of_source", "")})
        if dropped:
            state.add_event("manager", "spec_analyst", "note",
                            f"round {rnd}: {dropped} gap(s) dropped (already asked"
                            f"{', or no questions in the apply round' if mode == 'apply' else ''})",
                            stage="spec")
        if mode == "apply" or new_blocking == 0:
            st["converged"] = True
        if mode == "followup" and rnd >= max_rounds and new_blocking and not self_answer:
            state.add_event("manager", "human", "note",
                            f"round {rnd} still found {new_blocking} blocking gap(s); after these are "
                            f"answered the analysis stops asking (rule spec_analysis.max_rounds)", stage="spec")
            st["converged"] = True
        state.save()
    # Written and reviewed like any other artifact; the human signs it off at the gate.
    st["authored"] = True
    st.setdefault("round", 0)
    st.setdefault("history", [])
    state.add_event("spec_analyst", "spec_reviewer", "handoff", "verification spec ready for review",
                    stage="spec")
    state.save()
    review_stage(project, state, "spec", "spec_analyst", "write_spec", ["spec_reviewer"], False)
    return True


# ---------------------------------------------------------------------------
# Debug and coverage closure
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Failing tests: analysis, the skeptic, and the DUT bug list
# ---------------------------------------------------------------------------
BUG_OPEN = ("suspected", "confirmed", "retest")
TRIAGE_TASK = ("Task `triage`, {stage} iteration {it}: find why each of these failures happened and "
               "whose fix it is (see your role). The RTL is hidden: work from the spec, the "
               "environment and the logs.")
CHALLENGE_TASK = ("Task `challenge`: the failure analyst claims these failures are RTL bugs. Try to "
                  "prove each claim wrong (see your role); uphold only what survives.")


def _signature(text):
    t = re.sub(r"0x[0-9a-f]+|\b[0-9]+\b|@\s*[0-9.]+\s*[a-z]*", "#", (text or "").lower())
    return re.sub(r"\s+", " ", t).strip()[:300]


def match_bug(state, failure, statuses=BUG_OPEN):
    """The bug a failure belongs to: the same first error (numbers and times aside)."""
    import difflib
    sig = _signature(failure.get("first_error"))
    for b in state.d["bugs"]:
        if b["status"] in statuses and any(
                difflib.SequenceMatcher(None, sig, s).ratio() > 0.85 for s in b.get("signatures", [])):
            return b
    return None


def _runs_of(f):
    return [f"{f['test']}:{f['seed']}"] + list(f.get("also_seen_in") or [])


def write_bug_report(project, bug):
    path = project.path("reports", "bugs", f"{bug['id']}.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lines = [f"# {bug['id']} — {bug['title']}", "",
             f"Status: **{bug['status']}** · found {bug['found']} in stage {bug['stage']} · "
             f"confidence {bug.get('confidence', '?')}", "",
             "## What goes wrong", "",
             f"- **Expected** (per spec): {bug['expected']}",
             f"- **Observed** at the DUT's ports: {bug['observed']}",
             f"- **Spec**: {bug['spec_ref']}",
             f"- **AL IDs**: {', '.join(bug.get('al_ids') or []) or '—'}",
             f"- **First error**: `{bug['first_error']}`", "",
             "## Reproduce", "", f"```\n{bug['repro']}\n```", "",
             "Failing runs: " + ", ".join(f"`{r}`" for r in bug["runs"]), "",
             "## Why this is not the environment", "", bug.get("why_not_env") or "—", "",
             "## Evidence", "", bug.get("evidence") or "—", "",
             "## Independent check", "", bug.get("review") or "—", ""]
    if bug.get("history"):
        lines += ["## History", ""] + [f"- {h}" for h in bug["history"]] + [""]
    lines += ["_Found black-box: the verification team never saw the RTL._", ""]
    with open(path, "w") as f:
        f.write("\n".join(lines))
    return path


def add_bug(project, state, stage_id, failure, verdict, review, blocking):
    bug = {"id": f"B{len(state.d['bugs']) + 1}", "status": "suspected", "stage": stage_id,
           "title": verdict.get("title") or failure["first_error"][:80],
           "found": time.strftime("%Y-%m-%d %H:%M"), "runs": _runs_of(failure),
           "signatures": [_signature(failure["first_error"])],
           "first_error": failure["first_error"], "log": failure.get("log", ""),
           "blocking": bool(blocking), "history": []}
    for k in ("expected", "observed", "spec_ref", "al_ids", "evidence", "why_not_env", "repro",
              "confidence"):
        bug[k] = verdict.get(k, "")
    bug["review"] = review
    state.d["bugs"].append(bug)
    bug["report"] = os.path.relpath(write_bug_report(project, bug), project.root)
    state.add_event("failure_analyst", "human", "dut_bug",
                    f"{bug['id']} suspected RTL bug: {bug['title']} (report {bug['report']})",
                    stage=stage_id.split("_")[0], ref=bug["id"])
    state.save()
    return bug


def triage(project, state, stage_id, it, failures):
    """New failures → failure_analyst → (RTL-bug claims) → failure_reviewer → bug list.

    Returns what the analyst needs run next (for the next debug iteration)."""
    rule = project.rule("dut_bugs")
    st = state.stage(stage_id)
    new = []
    for f in failures:
        b = match_bug(state, f)
        if b:
            added = [r for r in _runs_of(f) if r not in b["runs"]]
            b["runs"] += added
            if added:
                write_bug_report(project, b)
            continue
        new.append(f)
    if not new:
        return []
    disputes = st.setdefault("disputes", {})
    payload = {
        "iteration": it, "failures": new,
        "known_bugs": [{k: b[k] for k in ("id", "title", "first_error", "status")}
                       for b in state.d["bugs"] if b["status"] in BUG_OPEN],
        "rejected_claims": [{"id": b["id"], "title": b["title"], "first_error": b["first_error"],
                             "engineer_says": b.get("human_reason", "")}
                            for b in state.d["bugs"] if b["status"] == "rejected"],
        "disputes": [d for sig, ds in disputes.items() for d in ds
                     if any(_signature(f["first_error"]) == sig for f in new)],
    }
    for f in new:
        state.add_event("debug_runner", "failure_analyst", "failure",
                        f"{f['id']} {f['test']}:{f['seed']}: {f['first_error'][:160]}", stage=stage_id)
    answer = call(project, state, "failure_analyst", TRIAGE_TASK.format(stage=stage_id, it=it),
                  "triage", payload, label=f"{stage_id}:triage{it}")
    by_id = {f["id"]: f for f in new}
    requests, claims = [], []
    for v in answer.get("verdicts", []):
        f = by_id.get(v["failure_id"])
        if f is None:
            continue
        if v["verdict"] == "dut_bug":
            claims.append(v)
        elif v["verdict"] == "needs_more_info":
            requests.append({"failure": f["id"], "test": f["test"], "seed": f["seed"],
                             "run": v.get("next_step", "")})
        state.add_event("failure_analyst", v.get("owner_role") or "debug_runner"
                        if v["verdict"] == "env_bug" else "human" if v["verdict"] == "spec_ambiguity"
                        else "debug_runner", "verdict",
                        f"{f['id']}: {v['verdict']} — {v.get('title', '')}", stage=stage_id)
    results = {}
    if claims and rule.get("challenge", True):
        ch = call(project, state, "failure_reviewer", CHALLENGE_TASK, "challenge",
                  {"claims": claims}, label=f"{stage_id}:challenge{it}")
        results = {r["failure_id"]: r for r in ch.get("results", [])}
    for v in claims:
        f = by_id[v["failure_id"]]
        r = results.get(v["failure_id"], {"upheld": True, "reason": "not challenged (rule dut_bugs)",
                                          "alternative_cause": ""})
        if r.get("upheld"):
            state.add_event("failure_reviewer", "failure_analyst", "approve",
                            f"{f['id']}: RTL bug claim upheld — {r.get('reason', '')[:160]}", stage=stage_id)
            add_bug(project, state, stage_id, f, v, r.get("reason", ""), rule.get("pause_on_new", False))
            continue
        sig = _signature(f["first_error"])
        ds = disputes.setdefault(sig, [])
        ds.append({"failure": f["id"], "claim": v.get("title", ""), "why_not_env": v.get("why_not_env", ""),
                   "reviewer": r.get("reason", ""), "alternative_cause": r.get("alternative_cause", "")})
        state.add_event("failure_reviewer", "failure_analyst", "notes",
                        f"{f['id']}: not an RTL bug — {r.get('alternative_cause') or r.get('reason', '')}"[:220],
                        stage=stage_id)
        state.save()
        if len(ds) >= int(rule.get("max_disputes", 2)) and autonomous(project):
            if not f.get("dispute_decided"):
                f["dispute_decided"] = True
                auto_decide(project, state, stage_id, "dispute",
                            f"{f['id']} ({f['test']}): treated as an environment problem (the reviewer's "
                            f"verdict) after {len(ds)} disputes", "analyst says RTL bug, reviewer says "
                            "environment", details={"failure": f, "disputes": ds})
        elif len(ds) >= int(rule.get("max_disputes", 2)):
            escalate(project, state, stage_id,
                     f"{f['id']} ({f['test']}): the failure analyst says RTL bug, the reviewer says "
                     f"environment, {len(ds)} times — your call",
                     {"failure": f, "disputes": ds})
    state.save()
    return requests


def debug_stage(project, state, stage_id="debug"):
    st = state.stage(stage_id)
    st["status"] = "in_progress"
    limit = project.rule("loops").get("max_debug_iterations", 5)
    while st.get("iteration", 0) < limit:
        check_pause(state)
        it = st.get("iteration", 0) + 1
        retest = [b for b in state.d["bugs"] if b["status"] == "retest"]
        state.add_event("environment_author", "debug_runner", "input",
                        f"{stage_id} {it}: environment to run", stage=stage_id)
        payload = {"iteration": it,
                   "known_bugs": [{k: b[k] for k in ("id", "title", "first_error", "runs")}
                                  for b in state.d["bugs"] if b["status"] in BUG_OPEN],
                   "retest": [{"bug": b["id"], "runs": b["runs"]} for b in retest],
                   "requests": st.pop("requests", [])}
        t0 = time.time()
        answer = call(project, state, "debug_runner",
                      f"Task `debug`, iteration {it}. Smoke test: "
                      f"{project.cfg.get('smoke_test') or 'as named in the VP'}.",
                      "debug", payload, label=f"{stage_id}:{it}")
        failures = answer.get("failures", [])
        st["iteration"] = it
        st["last"] = {"status": answer["status"], "failures": len(failures)}
        check_debug_coverage(project, state, stage_id, it, answer, t0)
        for b in retest:  # the designer said fixed: closed when no failure of it is left
            if any(match_bug(state, f, ("retest",)) is b for f in failures):
                b["status"] = "confirmed"
                b["history"].append(f"{time.strftime('%Y-%m-%d %H:%M')}: still fails after the fix")
                state.add_event("debug_runner", "human", "dut_bug", f"{b['id']} still fails after the fix",
                                stage=stage_id, ref=b["id"])
            else:
                b["status"] = "closed"
                b["history"].append(f"{time.strftime('%Y-%m-%d %H:%M')}: retest passed, closed")
                state.add_event("debug_runner", "human", "dut_bug", f"{b['id']} retest passed: closed",
                                stage=stage_id, ref=b["id"])
            write_bug_report(project, b)
        state.save()
        if answer["status"] == "blocked":
            escalate(project, state, stage_id, "debug blocked (infrastructure?)", answer)
        if answer["status"] == "clean" and not failures:
            st["status"] = "done"
            state.save()
            return
        drain_change_requests(project, state, stage_id)  # compile errors
        if failures:
            st["requests"] = triage(project, state, stage_id, it, failures)
            known = [f for f in failures if match_bug(state, f)]
            if len(known) == len(failures):
                ids = sorted({match_bug(state, f)["id"] for f in known})
                st["status"] = "done"
                st["known_failures"] = [{"run": r, "bug": match_bug(state, f)["id"]}
                                        for f in known for r in _runs_of(f)]
                state.add_event("manager", "human", "note",
                                f"{stage_id}: every failure left is a known RTL bug ({', '.join(ids)}); "
                                f"moving on", stage=stage_id.split("_")[0])
                state.save()
                check_pause(state)  # a new suspected bug waits for you when dut_bugs.pause_on_new
                return
            drain_change_requests(project, state, stage_id)  # the analyst's env fixes
    escalate(project, state, stage_id, f"still failing after {limit} debug iterations", st.get("last"))


def check_debug_coverage(project, state, stage_id, it, answer, t0):
    """After a debug run: keep its coverage percent, or make the missing report a visible problem.

    A failed coverage step does not stop debugging: it is an event, a line in the debug report,
    and a warning on the dashboard and in `status` until a coverage call passes."""
    import imc_report
    import supervisor
    calls = supervisor.sim_calls(project, t0, time.time())
    regressed = [c for c in calls if c["cmd"] == "regress" and not c.get("refused")]
    tried = [c for c in calls if c["cmd"] == "coverage"]
    lim = project.rule("run_limits")
    if not tried and lim.get("enabled", True) and not (
            lim.get("coverage_runs", True) and "coverage" in lim.get("commands", [])):
        return                      # you do not allow coverage runs
    if not tried and not regressed:
        return                      # no full regression in this iteration
    where = f"{stage_id} iteration {it}"
    failed = imc_report.last_failure(project, since=t0 - 1)
    if failed:
        problem = "the coverage step failed: " + failed[1]
    elif not tried:
        problem = "the regression ran, but the debug runner did not run `coverage` after it"
    else:
        problem = ""
    check = {"where": where, "time": time.strftime("%Y-%m-%d %H:%M"), "problem": problem,
             "percent": None if problem else answer.get("coverage_percent")}
    state.d["coverage_check"] = check
    if problem:
        state.add_event("manager", "human", "note", f"{where}: {problem}", stage=stage_id.split("_")[0])
        print(f"     COVERAGE PROBLEM, {where}: {problem}", flush=True)
        report = project.path("reports", f"debug_{it}.md")
        if os.path.exists(report):
            _append(report, f"\n## Coverage problem (added by the manager)\n\n{problem}\n")
        return
    st = dict(state.stage("closure"))
    why = record_al_coverage(project, st, None, since=t0 - 1)
    if why:
        check["note"] = f"status per rule not updated: {why}"
    elif check["percent"] is not None:
        st.update(coverage=check["percent"], coverage_from=where, holes=answer.get("coverage_holes", []))
        state.stage("closure").update(st)      # in place: the closure loop may hold this record


def closure_stage(project, state):
    import imc_report
    st = state.stage("closure")
    st["status"] = "in_progress"
    loops = project.rule("loops")
    goal = loops.get("coverage_goal_percent", 100)
    limit = loops.get("max_closure_iterations", 5)
    while st.get("iteration", 0) < limit:
        check_pause(state)
        it = st.get("iteration", 0) + 1
        t0 = time.time()
        answer = call(project, state, "debug_runner",
                      f"Task `coverage`, iteration {it}. Goal: {goal}% functional coverage.",
                      "debug", {"iteration": it}, label=f"closure:{it}")
        failed = imc_report.last_failure(project, since=t0 - 1)
        if failed:
            state.d["coverage_check"] = {"where": f"closure iteration {it}", "percent": None,
                                         "time": time.strftime("%Y-%m-%d %H:%M"),
                                         "problem": "the coverage step failed: " + failed[1]}
            escalate(project, state, "closure", "the coverage step failed, so there is no coverage report: "
                     + failed[1][:300], {"error": failed[1]})
        state.d.pop("coverage_check", None)
        st["coverage_from"] = f"closure iteration {it}"
        st["iteration"] = it
        st["coverage"] = answer.get("coverage_percent")
        st["holes"] = answer.get("coverage_holes", [])
        record_al_coverage(project, st, answer.get("al_coverage", []), since=t0)
        state.save()
        publish_site(project, state, f"closure:{it}")
        drain_change_requests(project, state, "closure")
        if answer.get("coverage_percent") is not None and answer["coverage_percent"] >= goal:
            break
        holes = answer.get("coverage_holes", [])
        if not holes:
            escalate(project, state, "closure", "coverage below goal but no holes reported", answer)
        for owner in ("sequences_author", "coverage_author"):
            mine = [h for h in holes if h["owner_role"] == owner]
            if not mine:
                continue
            state.add_event("debug_runner", owner, "holes",
                            f"{len(mine)} coverage hole(s): " + ", ".join(h["al_id"] for h in mine),
                            stage="closure", count=len(mine))
            task = ("Task `close_holes`: hit these coverage holes." if owner == "sequences_author"
                    else "These coverpoints look wrong (unreachable bins, wrong sampling). Fix them.")
            call(project, state, owner, task, "author", {"holes": mine}, label=f"closure:{it}:{owner}")
        drain_change_requests(project, state, "closure")
        state.d["stages"]["closure_debug"] = {"status": "pending"}
        debug_stage(project, state, "closure_debug")
    else:
        escalate(project, state, "closure",
                 f"coverage {st.get('coverage')}% < {goal}% after {limit} iterations; decide waivers",
                 {"coverage": st.get("coverage")})

    update_al_status(project, state, st)
    st["status"] = "done"
    state.save()


def record_al_coverage(project, st, agent_view, since):
    """Checked per AL ID: the manager's parse of the imc report; the agent's only as fallback.

    With no agent view (None) nothing is replaced when the report cannot be parsed. Returns why it
    could not, or None."""
    import imc_report
    import sitefacts

    al_ids = [a for a, r in sitefacts.parse_al(project.al_file()).items()
              if not r["removed"] and not r.get("assumption")]
    res, why = imc_report.evaluate(project, al_ids, since=since)
    if res is None and agent_view is None:
        return why
    if res is None:
        st["al_coverage"] = agent_view
        st["al_coverage_source"] = f"debug_runner's answer (manager could not parse: {why})"
        st["al_coverage_disagree"] = []
        print(f"     coverage per AL ID from the agent: {why}", flush=True)
        return why
    mine = {r["al_id"]: r for r in res["al_coverage"]}
    st["al_coverage"] = res["al_coverage"]
    st["al_coverage_source"] = f"{res['report']} (parsed by the manager, {res['entries']} entries)"
    st["al_coverage_disagree"] = [
        {"al_id": a["al_id"], "agent": a["status"], "report": mine[a["al_id"]]["status"]}
        for a in agent_view or [] if a["al_id"] in mine and a["status"] != mine[a["al_id"]]["status"]]
    if st["al_coverage_disagree"]:
        print(f"     debug_runner's per-ID coverage disagrees with the report on "
              f"{len(st['al_coverage_disagree'])} ID(s); the report wins", flush=True)


def expected_al_status(project, state):
    import sitefacts
    facts = sitefacts.collect(project, state)
    return {a["id"]: {"implemented": "V" if a["implemented"] == "yes" else "X",
                      "checked": "V" if a["checked"] == "hit" else "X",
                      "why": f"implemented={a['implemented']}, checked={a['checked']}"}
            for a in facts["attributes"] if not a["removed"] and not a.get("assumption")}


def al_status_mismatches(project, expected):
    import sitefacts
    actual = sitefacts.parse_al(project.al_file())
    out = []
    for aid, exp in expected.items():
        row = actual.get(aid)
        if row is None:
            continue
        got = (row["al_implemented"].strip("` *").upper()[:1] or "?",
               row["al_checked"].strip("` *").upper()[:1] or "?")
        if got != (exp["implemented"], exp["checked"]):
            out.append({"al_id": aid, "expected": exp, "found": {"implemented": got[0],
                                                                  "checked": got[1]}})
    return out


def update_al_status(project, state, st):
    """The AL's owner writes the columns; the manager says what they must be and checks."""
    expected = expected_al_status(project, state)
    task = ("Task `status_update`: set the Implemented / Checked columns of the AL to exactly "
            "the values in the data (computed by the manager from the AL tags in sv/ and the "
            "imc coverage report). Change nothing else in the file.")
    send = expected
    for _attempt in (1, 2):
        call(project, state, "al_author", task, "author",
             {"status": send, "source": st.get("al_coverage_source", "")},
             label="closure:al_status")
        wrong = al_status_mismatches(project, expected)
        if not wrong:
            return
        task = ("Task `status_update`, again: these AL rows still differ from the manager's "
                "values. Set them exactly; change nothing else.")
        send = {w["al_id"]: expected[w["al_id"]] for w in wrong}
    escalate(project, state, "closure", "the AL's Implemented/Checked columns do not match "
             "the coverage report after two updates", {"mismatches": wrong})


# ---------------------------------------------------------------------------
# Project site
# ---------------------------------------------------------------------------
SITE_TASK = (
    "Task `publish`: build or update the project site in site/ (see your role). "
    "The data for this task says why it runs now and what changed. The facts file is "
    "{facts}; the same facts are in site/data/facts.js, which the manager rewrites "
    "on every change: your pages read status from it, never hard-code it.")


def publish_site(project, state, reason, force=False):
    """Run the site author. Never stops the run: a failure is recorded, not escalated."""
    import sitefacts

    rule = project.rule("site")
    if not force:
        if not rule.get("enabled", False):
            return
        when = rule.get("after", "all")
        tag = reason.split(":")[0]
        if when != "all" and tag not in when:
            return
    site = state.d.setdefault("site", {"runs": []})
    facts = sitefacts.prepare(project, state)
    sitefacts.write_facts_js(project, facts)
    payload = {"reason": reason,
               "last_published": site.get("last_reason"),
               "problems_last_time": site.get("problems", []),
               "facts_file": project.path(".vai", "site", "facts.json"),
               "spec_html": facts["spec_rendered"],
               "totals": facts["totals"],
               "stages": facts["stages"]}
    print(f"== site ({reason})", flush=True)
    state.add_event("manager", "site_author", "input", f"facts for the site ({reason})", stage="site")
    retries = rule.get("max_fix_attempts", 1)
    for attempt in range(retries + 1):
        try:
            answer = _run_with_usage_retry(project, state, "site_author",
                                           SITE_TASK.format(facts=payload["facts_file"]), "site",
                                           payload, f"site:{reason}")
        except (AgentError, SupervisorStop) as e:
            site["problems"] = [f"site agent stopped: {e}"]
            state.save()
            return
        for q in answer.get("spec_questions", []):
            if _duplicate(dict(q, where=q.get("spec_ref", "")), state.d["questions"]) is None:
                state.add_question("site_author", dict(q, blocking=False))
        for fp in answer.get("fact_problems", []):
            state.add_event("site_author", "manager", "fact_problem",
                            f"{fp['al_id']}: {fp['problem']}", stage="site")
        facts = sitefacts.prepare(project, state)
        sitefacts.write_facts_js(project, facts)
        problems = sitefacts.check_site(project, facts)
        site.update(last_reason=reason, problems=problems,
                    fact_problems=answer.get("fact_problems", []),
                    pages=answer.get("pages", []), summary=answer.get("summary", ""))
        site["runs"].append({"reason": reason, "problems": len(problems)})
        state.save()
        if not problems:
            return
        payload = dict(payload, reason=f"{reason} (fix)", problems_last_time=problems)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def run(project, state, only=None, until=None):
    gates = project.rule("gates")
    if "spec" in state.d["stages"]:
        _migrate_spec_stage(state, state.d["stages"]["spec"])
        state.save()
    if autonomous(project):   # rule changes raised before autonomy: kept for the sign-off, not blocking
        for rc in state.d["rule_changes"]:
            if rc["status"] == "pending" and not rc.get("deferred"):
                rc["deferred"] = True
                auto_decide(project, state, _stage_of(state, rc["from_role"]), "rule_change",
                            f"{rc['id']} ({rc['from_role']}) kept for the next sign-off: "
                            f"{rc['proposed_change'][:160]}", "the team goes on with the current rules",
                            ref=rc["id"])
    if autonomous(project):   # questions asked of you before autonomy: the asking agent's answer
        for q in state.d["questions"]:
            if q["answer"] is not None:
                continue
            if q["from_role"] in ("spec_analyst", "spec_reviewer") and not self_answering(project):
                continue      # spec_analysis.self_answer off: the spec questions stay yours
            ans = q.get("assumption") or q.get("recommended") or ((q.get("options") or [None])[0])
            if not ans:
                continue
            _record_self_answer(project, state, q, ans, stage=_stage_of(state, q["from_role"]))
            auto_decide(project, state, _stage_of(state, q["from_role"]), "question",
                        f"{q['id']} ({q['from_role']}): {q['question'][:160]} → {str(ans)[:120]}",
                        "was waiting for you; answered with the asking agent's own answer",
                        ref=q["id"])
        write_questions_doc(project, state)
    if needs_explaining(project, state):
        clarify_questions(project, state)   # items raised before the question_writer explained them
    for stage_id, author, task, reviewers, two_way in STAGES:
        if only and stage_id != only:
            continue
        st = state.stage(stage_id)
        if st["status"] == "done":
            if state.d["gates"].get(stage_id) == "pending":
                check_pause(state)
            if until and stage_id == until:
                print(f"Stopped after stage {until} as asked.")
                return
            continue
        check_pause(state)
        print(f"== stage {stage_id}", flush=True)
        if stage_id == "spec":
            if not spec_stage(project, state):
                continue
        elif stage_id == "debug":
            debug_stage(project, state)
        elif stage_id == "closure":
            closure_stage(project, state)
        else:
            review_stage(project, state, stage_id, author, task, reviewers, two_way)
        publish_site(project, state, stage_id)
        if gates.get("enabled") and stage_id in gates.get("stages", []) \
                and state.d["gates"].get(stage_id) != "approved":
            state.d["gates"][stage_id] = "pending"
            state.add_event("manager", "human", "gate", f"{stage_id} waits for your sign-off",
                            stage=stage_id)
            state.save()
            check_pause(state)
        if until and stage_id == until:
            print(f"Stopped after stage {until} as asked.")
            return
    print("All stages done.")
