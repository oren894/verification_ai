"""`run --wait`: wait for the engineer without exiting, then go on by itself.

While waiting no agent runs: the process sleeps, checks `.vai/state.json`'s mtime every
`continue.poll_seconds`, and parses it only when it changed. It resumes when every item
the pause was for is settled (gate approved or rejected, question answered, escalation
resolved, bug decided, rule change applied or rejected, rules confirmed). Any other
change does not resume it. Gates are untouched: only the engineer settles them.
"""

import datetime
import json
import os
import re
import time

TIMED_OUT = 4


# ---------------------------------------------------------------------------
# What a pause waits for
# ---------------------------------------------------------------------------
def blocking_items(d):
    """Keys of everything that stops the run, with the same conditions as State.blockers()."""
    out = []
    out += [f"question:{q['id']}" for q in d.get("questions", []) if q.get("blocking") and q.get("answer") is None]
    out += [f"rule_change:{r['id']}" for r in d.get("rule_changes", [])
            if r.get("status") == "pending" and not r.get("deferred")]
    out += [f"bug:{b['id']}" for b in d.get("bugs", []) if b.get("status") == "suspected" and b.get("blocking")]
    out += [f"escalation:{e['id']}" for e in d.get("escalations", []) if e.get("status") == "open"]
    out += [f"gate:{g}" for g, s in d.get("gates", {}).items() if s == "pending"]
    return out


def _find(items, item_id):
    for it in items:
        if it.get("id") == item_id:
            return it
    return None


def settled(key, d, fingerprint=None):
    """True when the engineer has acted on the item (or it no longer exists)."""
    kind, _, ident = key.partition(":")
    if kind == "gate":
        return d.get("gates", {}).get(ident) != "pending"
    if kind == "rules":
        return fingerprint is not None and d.get("rules_confirmed") == fingerprint
    lists = {"question": "questions", "rule_change": "rule_changes", "bug": "bugs",
             "escalation": "escalations"}
    it = _find(d.get(lists.get(kind, ""), []), ident)
    if it is None:
        return True
    if kind == "question":
        return it.get("answer") is not None or not it.get("blocking")
    if kind == "rule_change":
        return it.get("status") != "pending"
    if kind == "bug":
        return it.get("status") != "suspected"
    if kind == "escalation":
        return it.get("status") != "open"
    return False


def label(key):
    kind, _, ident = key.partition(":")
    return {"gate": f"sign-off of {ident}", "question": f"answer to {ident}",
            "rule_change": f"decision on rule change {ident}", "bug": f"decision on RTL bug {ident}",
            "escalation": f"decision on escalation {ident}",
            "rules": "rules confirmation (vmanager.py rules confirm)"}.get(kind, key)


# ---------------------------------------------------------------------------
# The wait
# ---------------------------------------------------------------------------
def wait_for(state_path, keys, poll_s, max_wait_s, fingerprint=lambda: None, heartbeat=None,
             sleep=time.sleep, clock=time.time, log=print, on_start=None):
    """Block until every key is settled ("resumed") or max_wait_s pass with no change at all
    in the state file ("timed_out"). Returns (outcome, detail)."""
    def stat():
        try:
            return os.stat(state_path).st_mtime_ns
        except OSError:
            return None

    def load():
        if not os.path.exists(state_path):
            return {}    # a new project: nothing saved yet
        try:
            with open(state_path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None  # being rewritten: look again at the next poll

    last_mtime, last_d = stat(), load()
    while last_d is None:           # being rewritten right now
        sleep(min(poll_s, 1.0))
        last_mtime, last_d = stat(), load()
    last_change = clock()
    # Settled between the pause and now (the engineer was quick): go on at once.
    fp = fingerprint() if any(k.startswith("rules:") for k in keys) else None
    pending = [k for k in keys if not settled(k, last_d, fp)]
    if not pending:
        return "resumed", ", ".join(label(k) for k in keys)
    if on_start:
        on_start()                  # announce the wait only once the baseline is read
    while True:
        sleep(poll_s)
        if heartbeat:
            heartbeat()
        m = stat()
        if m != last_mtime:
            d = load()
            if d is None:
                continue
            last_mtime = m
            if d != last_d:
                last_change = clock()
                last_d = d
                fp = fingerprint() if any(k.startswith("rules:") for k in pending) else None
                done = [k for k in pending if settled(k, d, fp)]
                pending = [k for k in pending if k not in done]
                if done:
                    log(f"[continue] settled: {', '.join(label(k) for k in done)}")
                if not pending:
                    return "resumed", ", ".join(label(k) for k in keys)
                log(f"[continue] state changed; still waiting for: {', '.join(label(k) for k in pending)}")
        if clock() - last_change >= max_wait_s:
            return "timed_out", ", ".join(label(k) for k in pending)


# ---------------------------------------------------------------------------
# Usage limit of the agents' account
# ---------------------------------------------------------------------------
USAGE_RE = re.compile(r"usage[_ ]limit|hit your limit|\d+-hour limit|weekly limit|session limit|"
                      r"rate[_ ]limit", re.I)


def is_usage_limit(text):
    return bool(text and USAGE_RE.search(text))


def parse_reset(text, now=None):
    """The reset time (epoch seconds) in a usage-limit message, or None.

    Understands `…limit reached|1767000000`, `resets at 2026-12-22T15:00:00+00:00`,
    and `resets 3pm` / `resets 3:30 pm (Europe/Berlin)` (the next such time)."""
    now = time.time() if now is None else now
    text = text or ""
    m = re.search(r"\|\s*(\d{10})\b", text) or re.search(r"\breset\w*\D{0,20}?(\d{10})\b", text, re.I)
    if m:
        return float(m.group(1))
    m = re.search(r"\bresets?\s*(?:at|on)?\s*(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)",
                  text, re.I)
    if m:
        iso = m.group(1).replace("Z", "+00:00")
        try:
            t = datetime.datetime.fromisoformat(iso)
        except ValueError:
            t = None
        if t:
            return t.timestamp() if t.tzinfo else time.mktime(t.timetuple())
    m = re.search(r"\bresets?\s*(?:at)?\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(?:\(([\w/+-]+)\))?", text, re.I)
    if m and (m.group(3) or m.group(2)):
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        if m.group(3):
            hour = hour % 12 + (12 if m.group(3).lower() == "pm" else 0)
        tz = None
        if m.group(4):
            try:
                import zoneinfo
                tz = zoneinfo.ZoneInfo(m.group(4))
            except Exception:
                tz = None
        base = datetime.datetime.fromtimestamp(now, tz) if tz else datetime.datetime.fromtimestamp(now)
        t = base.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
        if t.timestamp() <= now:
            t += datetime.timedelta(days=1)
        return t.timestamp()
    return None


def usage_wait_s(text, attempt, now=None, margin_s=60, cap_s=3600):
    """How long to wait before retrying: until the reset time (+ margin), or a back-off of
    5, 10, 20, 40 minutes, then 1 h. A reset time more than a day away is not believed."""
    now = time.time() if now is None else now
    reset = parse_reset(text, now)
    if reset is not None and 0 <= reset - now <= 86400:
        return reset - now + margin_s
    return min(cap_s, 300 * 2 ** max(0, attempt - 1))
