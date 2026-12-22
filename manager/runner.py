"""Run one agent: build its prompts, launch `claude -p`, guard ownership, log."""

import datetime
import json
import os
import subprocess
import time

import ownership
import runlock
import schemas
import supervisor
from config import VAI_HOME, today_mm_yyyy

READ_TOOLS = ["Read", "Glob", "Grep"]
SHELL_READONLY = ["Bash(ls *)", "Bash(wc *)", "Bash(diff *)",
                  "Bash(git status*)", "Bash(git diff*)", "Bash(git log*)"]


class AgentError(Exception):
    pass


class UsageLimit(AgentError):
    """The account's usage limit stopped the run; `text` holds the message (reset time)."""
    def __init__(self, msg, text):
        super().__init__(msg)
        self.text = text


def _fail(msg, text):
    import autocontinue
    if autocontinue.is_usage_limit(text):
        return UsageLimit(msg, text)
    return AgentError(msg)


# Shell commands that print file contents: not allowed while the RTL is hidden.
SHELL_SHOWS_CONTENT = {"Bash(diff *)", "Bash(git diff*)", "Bash(git log*)"}


def _tools(project, access):
    sim = f"Bash(python3 {os.path.join(VAI_HOME, 'manager', 'vai_sim.py')} *)"
    shell = [c for c in SHELL_READONLY
             if not (project.hidden_dirs() and c in SHELL_SHOWS_CONTENT)]
    if access == "read":
        return READ_TOOLS, READ_TOOLS + ["Bash(ls *)"], "default"
    builtin = READ_TOOLS + ["Edit", "Write", "Bash"]
    return builtin, READ_TOOLS + ["Edit", "Write", sim] + shell, "acceptEdits"


def hidden_deny_rules(project):
    """Permission rules that make the hidden folders invisible to every tool."""
    rules = []
    hidden = project.hidden_dirs()
    if hidden:
        hidden = hidden + [project.raw_log_dir()]
    for d in hidden:
        rel = os.path.relpath(d, project.root).replace(os.sep, "/")
        rules += [f"Read(/{d}/**)", f"Read(/{d})", f"Edit(/{d}/**)", f"Write(/{d}/**)",
                  f"Bash(*{d}*)"]
        if not rel.startswith(".."):
            rules += [f"Read({rel}/**)", f"Bash(*{rel}/*)", f"Bash(*{rel})"]
    return rules


def _inputs_section(project, role):
    lines = []
    want = role["inputs"]
    derived = project.derived_spec_file()
    if "specs" in want:
        if os.path.exists(derived) and role.get("prompt") != "agents/spec_analyst.md":
            lines.append(f"- **Verification spec (binding; our closed spec, written from the "
                         f"source documents and the human's answers)**: {derived}")
            lines.append("- Source documents (background; where they differ from the "
                         "verification spec, the verification spec wins): " + ", ".join(project.specs()))
        else:
            lines.append("- Specification (read all): " + ", ".join(project.specs()))
    if "derived_spec" in want and "specs" not in want:
        lines.append(f"- Verification spec: {derived}")
    answers = project.path("docs", "spec_answers.md")
    if "spec_answers" in want and os.path.exists(answers):
        lines.append(f"- Spec answers (binding): {answers}")
    decisions = project.path("docs", "decisions.md")
    if os.path.exists(decisions):
        lines.append(f"- Human decisions (binding): {decisions}")
    if "al" in want:
        lines.append(f"- Attribute List: {project.al_file()}")
    if "vp" in want:
        lines.append(f"- Verification Plan: {project.vp_file()}")
    if "conventions" in want:
        lines.append(f"- Conventions: {project.conventions_file()}")
    if "reference_envs" in want and project.cfg.get("reference_envs"):
        lines.append("- Reference environments (read-only, style source): "
                     + ", ".join(project.cfg["reference_envs"]))
    if "ips" in want and project.ip_dirs():
        lines.append("- Reusable IPs (read-only): " + ", ".join(project.ip_dirs()))
    if "env" in want:
        lines.append(f"- The environment built so far: {project.root} (sv/, list_full.f, scripts/)")
    if "reports" in want:
        lines.append(f"- Debug and coverage reports: {project.path('reports')}")
    if "site_facts" in want:
        lines.append(f"- Site facts from the manager (status per AL ID, binding): "
                     f"{project.path('.vai', 'site', 'facts.json')}; pre-rendered spec HTML in "
                     f"{project.path('.vai', 'site', 'spec')}")
    return "\n".join(lines)


def _owns(project, role):
    return [p.replace("{b}", project.block) for p in role["owns"]]


def build_prompt(project, role_name, task, payload=None):
    role = project.roles[role_name]
    owns = _owns(project, role)
    parts = [
        f"# Task\n\nYou are `{role_name}`.\n\n{task.strip()}",
        "# Project\n\n"
        f"- Root: {project.root}\n- Block prefix `<b>`: {project.block}\n"
        f"- Project name: {project.cfg.get('project_name')}\n"
        f"- Author: {project.cfg.get('author')}\n- Company: {project.cfg.get('company')}\n"
        f"- Date for headers: {today_mm_yyyy()}\n"
        f"- RTL file list: {project.cfg.get('rtl_filelist') or 'none yet (no RTL)'}",
        "# Inputs\n\n" + _inputs_section(project, role),
        "# Files you own\n\n" + ("\n".join(f"- `{p}`" for p in owns) if owns
                                  else "None: you only answer with JSON. Do not create or change files."),
    ]
    if payload is not None:
        parts.append("# Data for this task (JSON)\n\n```json\n"
                     + json.dumps(payload, indent=2) + "\n```")
    parts.append("# Answer\n\nWhen done, answer with the JSON object the schema asks for.")
    return "\n\n".join(parts)


def build_system(project, role_name):
    role = project.roles[role_name]
    with open(os.path.join(VAI_HOME, role["prompt"])) as f:
        role_text = f.read()
    return role_text.strip() + "\n\n# Rules\n\n" + project.prompt_rules()


def run_agent(project, state, role_name, task, kind, payload=None, label=""):
    """Run one agent and return its structured answer (a dict)."""
    role = project.roles[role_name]
    rt = project.rule("agents_runtime")
    budget = project.rule("budget")
    if budget.get("enabled") and budget.get("usd_total") is not None \
            and state.d["cost_usd"] >= budget["usd_total"]:
        raise AgentError(f"budget reached: ${state.d['cost_usd']:.2f}")

    access = role["access"]
    builtin, allowed, mode = _tools(project, "read" if access == "read" else "write")
    model = rt.get("models", {}).get(role_name, rt.get("model", "opus"))

    extra_dirs = [VAI_HOME] + list(project.cfg.get("reference_envs", []))
    extra_dirs += [d for d in project.ip_dirs() if not d.startswith(project.root)]
    extra_dirs += [os.path.dirname(s) for s in project.specs() if not s.startswith(project.root)]
    hidden = project.hidden_dirs()
    extra_dirs = sorted(set(d for d in extra_dirs if os.path.isdir(d)
                            and not any(d == h or d.startswith(h + os.sep) for h in hidden)))
    deny = []
    for d in extra_dirs:
        deny += [f"Edit(/{d}/**)", f"Write(/{d}/**)"]
    # The manager's own records (state, logs, sim journal, site facts) are never agents' to write.
    for d in (project.path(".vai"), project.path("site", "data")):
        deny += [f"Edit(/{d}/**)", f"Write(/{d}/**)"]
    agents_page = project.path("site", "agents.html")
    deny += [f"Edit(/{agents_page})", f"Write(/{agents_page})"]
    deny += hidden_deny_rules(project)
    # vai_sim waits for grid jobs: let its Bash call last as long as a job may.
    job_ms = str(int(project.rule("eda").get("job_timeout_s", 7200)) * 1000 + 600000)
    settings = {"permissions": {"deny": deny},
                "env": {"BASH_DEFAULT_TIMEOUT_MS": job_ms, "BASH_MAX_TIMEOUT_MS": job_ms}}

    owns = _owns(project, role)
    prompt = build_prompt(project, role_name, task, payload)
    system = build_system(project, role_name)

    for attempt in (1, 2):
        cmd = [rt.get("claude", "claude"), "-p",
               "--output-format", "json",
               "--json-schema", json.dumps(schemas.BY_KIND[kind]),
               "--append-system-prompt", system,
               "--model", model,
               "--tools", ",".join(builtin),
               "--allowedTools", " ".join(allowed),
               "--permission-mode", mode,
               "--settings", json.dumps(settings)]
        if rt.get("effort"):
            cmd += ["--effort", rt["effort"]]
        if budget.get("enabled") and budget.get("usd_per_run"):
            cmd += ["--max-budget-usd", str(budget["usd_per_run"])]
        for d in extra_dirs:
            cmd += ["--add-dir", d]

        state.d["active"] = {"role": role_name, "label": label or kind, "kind": kind,
                             "since": time.strftime("%Y-%m-%d %H:%M:%S"), "attempt": attempt}
        runlock.update(state="running", agent=role_name, agent_label=label or kind,
                       agent_since=state.d["active"]["since"], waiting_for=[])
        state.save()
        before = ownership.snapshot(project.root)
        t0 = time.time()
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        print(f"  -> {role_name} [{label or kind}] (model {model}) ...", flush=True)
        try:
            proc = subprocess.run(cmd, input=prompt, cwd=project.root, capture_output=True,
                                  text=True, timeout=rt.get("run_timeout_s", 10800))
        except subprocess.TimeoutExpired:
            ownership.enforce(project.root, before, owns)
            state.d["active"] = None
            runlock.update(agent=None)
            state.save()
            raise AgentError(f"{role_name} timed out")
        allowed_changes, violations = ownership.enforce(project.root, before, owns)
        state.d["active"] = None
        runlock.update(agent=None)
        last = state.d.setdefault("last_runs", {})

        log = {"role": role_name, "label": label, "kind": kind, "attempt": attempt,
               "prompt": prompt, "returncode": proc.returncode,
               "stderr": proc.stderr[-4000:], "changes": allowed_changes,
               "violations": violations}
        try:
            out = json.loads(proc.stdout)
        except ValueError:
            log["stdout"] = proc.stdout[-4000:]
            _write_log(project, stamp, role_name, log)
            raise _fail(f"{role_name} returned no JSON (rc {proc.returncode}): "
                        f"{proc.stderr[-500:]}", proc.stderr[-2000:] + proc.stdout[-2000:])
        log["result"] = out
        _write_log(project, stamp, role_name, log)

        state.d["runs"] += 1
        state.d["cost_usd"] += float(out.get("total_cost_usd") or 0.0)
        state.save()

        ok = not (out.get("is_error") or out.get("structured_output") is None)
        last[role_name] = {"label": label or kind, "ok": ok,
                           "t": time.strftime("%Y-%m-%d %H:%M:%S"),
                           "summary": ((out.get("structured_output") or {}).get("summary")
                                       or str(out.get("subtype") or ""))[:300],
                           "cost": float(out.get("total_cost_usd") or 0.0),
                           "violations": len(violations)}
        if violations:
            state.add_event("manager", role_name, "ownership",
                            f"reverted {len(violations)} change(s) outside its files",
                            stage=(label or kind).split(":")[0])
        state.save()
        if not ok:
            raise _fail(f"{role_name} failed: {out.get('subtype')} "
                        f"{str(out.get('result'))[:500]}",
                        f"{out.get('subtype')} {out.get('result')} {out.get('error', '')}")
        answer = out["structured_output"]
        print(f"     {answer.get('summary', '')[:300]}", flush=True)

        if not violations:
            _supervise(project, state, role_name, label or kind, kind, answer, attempt,
                       before, allowed_changes, violations, t0, out.get("permission_denials"))
            return answer
        print(f"     ownership: reverted {len(violations)} change(s) outside {role_name}'s files",
              flush=True)
        if attempt == 2:
            answer.setdefault("summary", "")
            answer["summary"] += f" [manager: reverted out-of-ownership changes {violations}]"
            _supervise(project, state, role_name, label or kind, kind, answer, attempt,
                       before, allowed_changes, violations, t0, out.get("permission_denials"))
            return answer
        prompt = (prompt + "\n\n# Ownership violation in your previous attempt\n\n"
                  "These changes were outside your files and were reverted: "
                  + ", ".join(f"{p} ({k})" for p, k in violations)
                  + ". Redo the task touching only your files; put what you need from others "
                    "in change_requests.")
    return answer


def _supervise(project, state, role_name, label, kind, answer, attempt, before,
               changes, violations, t0, denials=None):
    """Hand the run to the supervisor (never for the supervisor's own runs)."""
    if role_name == "supervisor" or not project.rule_on("supervisor"):
        return
    after = ownership.snapshot(project.root)
    diff, added, removed = supervisor.diffs(before, after, changes)
    run = {"role": role_name, "label": label, "kind": kind, "answer": answer,
           "attempt": attempt, "changes": changes, "violations": violations,
           "sim_calls": supervisor.sim_calls(project, t0, time.time()),
           "before": before, "after": after, "diff": diff, "added": added, "removed": removed,
           "denials": denials or []}
    supervisor.supervise(project, state, run, run_agent)


def _write_log(project, stamp, role_name, log):
    path = project.vai_dir("logs", f"{stamp}_{role_name}.json")
    with open(path, "w") as f:
        json.dump(log, f, indent=2)
