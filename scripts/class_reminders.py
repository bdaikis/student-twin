"""Class reminders, run every minute by Hermes's scheduler with no model call:

    hermes cron create "* * * * *" --no-agent --script class_reminders.py --deliver telegram ...
"""
import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mcp_servers"))

from portal import check_in, checked_in
import timetable  # noqa: E402
from common import (DATA, PRESENT, announcement_posts, class_announcements, course_id,  # noqa: E402
                    match_course, moodle, remember_sessions, remembered_session, session_for, totals_verdict)

STATE = DATA / "reminders_state.json"
CHECK_IN_WINDOW = timedelta(minutes=15)
ONE_MINUTE = timedelta(minutes=1)
# The job starts near the end of each minute and reading SPeCTRUM takes seconds more: a last try
# one minute before the deadline reached the submit after it (GIG1003, 7 Dec 2026, 17:15:01).
LAST_TRY_BEFORE = timedelta(minutes=3)


def reason(result: str) -> str:
    """check_in()'s answer, for Bhanu: without the hints meant for the model."""
    for cut in (" Call attendance_today", " (Saved", " Check in yourself"):
        result = result.split(cut, 1)[0]
    return result.strip()[:300]


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    cutoff = (timetable.now() - timedelta(days=2)).isoformat()
    state = {k: v for k, v in state.items() if v.get("start", "") >= cutoff}
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(STATE)


def heading(b, where: str | None = None) -> str:
    where = where or ("online" if b.online else b.location)
    return f"{b.code} {b.name.title()} {b.activity.lower()}, {where}, {b.start:%H:%M}–{b.end:%H:%M}."


def announced(b, cid) -> tuple[str | None, list[str]]:
    """Where the class is and the course's announcements about its day; the timetable's room and a
    note when SPeCTRUM's forums can't be read."""
    try:
        return class_announcements(b, announcement_posts({cid: b.code}) if cid else [])
    except Exception:
        return None, ["(Couldn't read the course's announcements just now.)"]


def message(first: str, notes: list[str]) -> str:
    return "\n".join([first, *notes])


def main() -> None:
    now = timetable.now()
    state = load_state()
    messages = []
    for b in timetable.classes():
        if not (b.start - timedelta(minutes=5) <= now < b.end):
            continue
        key = f"{b.code}-{b.start.isoformat()}"
        entry = state.setdefault(key, {"start": b.start.isoformat()})
        match = match_course(b.code)
        cid = course_id(match[1]) if not isinstance(match, str) else None
        if b.activity == "LAB":
            if not entry.get("reminded"):
                where, notes = announced(b, cid)
                messages.append(message(f"{heading(b, where)} Lab attendance is taken in person.", notes))
                entry["reminded"] = True
            continue
        deadline = min(b.start + CHECK_IN_WINDOW, b.end)
        if now < b.start or now >= deadline or entry.get("followed_up"):
            continue
        fallback_at = max(b.start, deadline - LAST_TRY_BEFORE)
        retry = entry.get("reminded", False)
        if retry:
            if now < fallback_at:
                continue
            notes = []
        else:
            if "check_in_at" not in entry:
                last_slot = max(0, (fallback_at - b.start) // ONE_MINUTE - 1)
                minute = random.randint(1, last_slot) if last_slot else 0
                entry["check_in_at"] = (b.start + minute * ONE_MINUTE).isoformat()
            if now < datetime.fromisoformat(entry["check_in_at"]):
                continue
            notes = []
            entry["reminded"] = True
        final_attempt = now >= fallback_at
        entry["followed_up"] = final_attempt
        save_state(state)
        try:
            if checked_in(b):
                entry["followed_up"] = True
                continue
            acts = [a for a in moodle().attendance(cid, fresh=True)
                    if dict(a["rows"]).get("Total number of sessions") != "0"] if cid else []
            if not retry:
                entry["before"] = {str(a["cmid"]): dict(a["rows"]) for a in acts}
            remember_sessions(b.code, acts)
            session = session_for(b, acts)
            if retry:
                session = session or remembered_session(b.code, b)
            status = session["status"] if session else ""
            if status:
                entry["followed_up"] = True
                if not retry or not PRESENT.search(status):
                    if not retry:
                        _, notes = announced(b, cid)
                    advice = "" if PRESENT.search(status) else " If you're there, tell the lecturer."
                    messages.append(message(f"{b.code}: SPeCTRUM shows you {status}.{advice}", notes))
                continue
            if retry and not session and totals_verdict(b, acts)[0]:
                continue
            if not acts and not retry:
                entry["followed_up"] = True
                where, notes = announced(b, cid)
                if notes and notes[0].startswith("Announcement"):
                    messages.append(message(heading(b, where), notes))
                continue
            if session and session["open"]:
                result = check_in(b, deadline)
                if result.startswith(("Checked in on SPeCTRUM", "SPeCTRUM already shows",
                                      "Already checked in on SPeCTRUM")):
                    entry["followed_up"] = True
                    if not retry:
                        _, notes = announced(b, cid)
                    messages.append(message(result, notes))
                    continue
                # Until 7 Dec 2026 the reason was dropped and he only saw "unconfirmed".
                notes = [*notes, f"SPeCTRUM: {reason(result)}"]
            elif acts:
                notes = [*notes, "SPeCTRUM shows no open check-in for this class yet."]
        except Exception as exc:
            notes = [*notes, f"SPeCTRUM check-in error: {exc}"]
        if not retry:
            _, announcement_notes = announced(b, cid)
            notes.extend(announcement_notes)
        if final_attempt or timetable.now() >= deadline:
            entry["followed_up"] = True
            messages.append(message(f"{b.code}: Automatic check-in is still unconfirmed. "
                                    "Please check SPeCTRUM and mark it manually if needed.", notes))
        else:
            messages.append(message(f"{b.code}: Check-in is unconfirmed. I'll try again by {fallback_at:%H:%M}.", notes))
    save_state(state)
    if messages:
        print("\n\n".join(messages))


if __name__ == "__main__":
    main()
