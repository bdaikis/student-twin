"""Student Twin portal tools: timetable, course material, attendance and Bhanu's own check-in.

An MCP server Hermes starts over stdio. Unlike desktop.py it touches nothing on the computer, so it
is enabled for Telegram as well as the widget and CLI: Bhanu can ask for his timetable or check in
to a class from his phone.

Reads go through moodle.py's read-only allowlist. The one write is mark_attendance: Bhanu's own
SPeCTRUM check-in for the class he is in. Class reminders handle scheduled check-ins.

"""
import json
import msvcrt
import re
import time
from datetime import datetime, timedelta

from mcp.server.mcpserver import MCPServer

import course_files
import deadlines as dl
import timetable
from common import (DATA, PRESENT, RELATIVE_DAYS, announcement_posts, course_contents, course_id, match_course,
                    moodle, post_text, remember_sessions, remembered_session, session_for, totals_verdict)

server = MCPServer(
    "portal",
    instructions=(
        "Bhanu's university timetable, course material and attendance on SPeCTRUM (UM's Moodle). "
        "Call mark_attendance only when Bhanu asks to check in. The scheduler handles automatic check-ins. "
        "For announcements or what a lecturer posted, call announcements."
    ),
)

SNAPSHOTS = DATA / "attendance_snapshots"
LOG = DATA / "attendance_log.jsonl"


def _until(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    if minutes < 60:
        return f"in {minutes} min"
    h, m = divmod(minutes, 60)
    if h < 24:
        return f"in {h} h {m} min" if m else f"in {h} h"
    return f"in {h // 24} day{'s' if h // 24 > 1 else ''}"


@server.tool()
def now() -> str:
    """The current date and time where Bhanu is (Malaysia, UTC+08:00), the week of his semester, and
    the class he is in now or has next. Call it for "what time is it", "what's the date", "what day is
    it", "what's next", "how long until my class", or anything that depends on today: the date in your
    prompt is when this conversation started and can be days old, and you have no clock or terminal."""
    t = timetable.now()
    lines = [f"{t:%A %d %B %Y, %H:%M} (Malaysia time, UTC+08:00)."]
    status = timetable.semester_status(t)
    if status:
        lines.append(status[0].upper() + status[1:] + ".")
    try:
        classes = timetable.classes()
    except RuntimeError as exc:
        lines.append(f"Timetable unavailable: {exc}")
        return " ".join(lines)
    running = [b for b in classes if b.start <= t < b.end]
    upcoming = [b for b in classes if b.start > t][:1]
    for b in running:
        lines.append(f"Now: {b.line()} (ends at {b.end:%H:%M}).")
    if upcoming:
        b = upcoming[0]
        lines.append(f"Next: {b.line()} ({_until(b.start - t)}).")
    elif not running:
        lines.append("No more classes in the timetable.")
    return " ".join(lines)


@server.tool()
def deadlines(days: int = 7, course: str = "") -> str:
    """What Bhanu has to hand in or sit: everything due in the next `days` days (default 7), soonest
    first, then briefly what comes later this semester. Covers SPeCTRUM (assignments with his submission
    status, quizzes with his attempts, other due items), tests and dates from the course-information
    forms, and deadlines he added himself. `course` narrows it to one course. Use it for "what's due
    this week", "anything for SIF1006", and "when is X due" (pass days=150 so later items are
    included). Always check here before saying something is or isn't due. Nothing whose date has
    passed is kept: for "what's overdue" or a test that already happened, say the twin only tracks
    what is still to come."""
    note = ""
    try:
        dl.refresh()
    except Exception as exc:
        note = f"\n(Couldn't refresh from SPeCTRUM: {exc}. This is what was read last time.)"
    now = timetable.now()
    ts = int(now.timestamp())
    rows = dl.upcoming(max(1, min(int(days), 200)), course)
    # Only what is still to come: past items are dropped, submitted or not (Bhanu, 9 Nov 2026).
    soon = [r for r in rows if r["due"] >= ts]
    scope = f" for {course}" if course.strip() else ""
    parts = [f"As of {now:%a %d %b %H:%M}{scope}:"]
    if soon:
        parts.append(f"Due in the next {days} days:\n" + "\n".join(f"- {dl.line(r, now)}" for r in soon))
    else:
        parts.append(f"Nothing due in the next {days} days.")
    # Always show what lies beyond the window, briefly: a question about a later item ("when is
    # Project 2 due?") must not get "not found" because the window was a week (eval, 20 Oct 2026).
    shown = {r["key"] for r in rows}
    later = [r for r in dl.upcoming(200, course) if r["due"] >= ts and r["key"] not in shown]
    if later:
        parts.append("Later this semester:\n" + "\n".join(f"- {dl.line(r, now)}" for r in later))
    return "\n".join(parts) + note


@server.tool()
def add_deadline(course: str, title: str, when: str, note: str = "") -> str:
    """Add a deadline or test Bhanu tells you about that SPeCTRUM doesn't list, e.g. course "SIF1014",
    title "Test 1", when "Tue 27 Oct" (or "27 Oct 9am", "next Monday", "week 8"). With no time, his
    class time that day is used if he has one, otherwise the end of the day. Adding the same title
    again updates its date. Only when he asks."""
    return dl.add(course, title, when, note)


@server.tool()
def dismiss_deadline(course: str, title: str, when: str = "", restore: bool = False) -> str:
    """Hide a deadline Bhanu says doesn't matter (e.g. it carries no marks), so it no longer appears in
    what's due, the digests or the reminders. `when` (its due date) picks between items with the
    same title; `restore=True` brings it back. Only when he asks."""
    return dl.dismiss(course, title, when, restore)


@server.tool()
def download_course_files(course: str = "", what: str = "notes", match: str = "", allow_large: bool = False) -> str:
    """Save Bhanu's course files from the portal into his course folders on this computer (no browser),
    and say where they went. `course`: code or part of a name; empty means every course he downloads
    from. `what`: "notes" (documents and slides, the default) or "all" (any file type). Videos are
    never downloaded and some courses are excluded by his choice; don't offer either. `match`: words that narrow it
    ("module 3", "tutorial"). Files he already has are skipped. Over 200 MB it asks first: tell him
    the size and call again with allow_large=True only if he agrees. Use this, not the browser, when he
    asks to download or get course files; the folder it names can be passed to later steps."""
    return course_files.download(course, what, match, allow_large)


@server.tool()
def remove_deadline(course: str, title: str) -> str:
    """Remove a deadline Bhanu added himself (or one taken from a course form), by course and title.
    Deadlines from SPeCTRUM can't be removed. Only when he asks."""
    return dl.remove(course, title)


@server.tool()
def timetable_day(day: str = "today") -> str:
    """Bhanu's classes on a day, from his calendar: time, course, lecture or lab, room (or online).
    `day` is "today", "tomorrow", a weekday ("friday": the coming one) or a date ("16 Oct")."""
    when = timetable.parse_day(day)
    if isinstance(when, str):
        return when
    try:
        blocks = timetable.on_day(when)
    except RuntimeError as exc:
        return str(exc)
    if not blocks:
        return f"No classes on {when:%A %d %b}."
    return f"{when:%A %d %b}:\n" + "\n".join(f"- {b.line()}" for b in blocks)


@server.tool()
def course_materials(course: str) -> str:
    """List what is posted in one of Bhanu's courses on the university portal, section by section:
    lecture notes, slides, tutorials, assignments, quizzes, forums. `course` is a code ("SIF1014")
    or part of a name ("vibrations")."""
    got = course_contents(course)
    if isinstance(got, str):
        return got
    code, info, sections = got
    lines = [f"{code} {info['name']}:"]
    for sec in sections:
        lines.append(f"## {sec['name']}")
        for m in sec["modules"]:
            files = f" (files: {', '.join(m['files'][:4])}{'…' if len(m['files']) > 4 else ''})" if m["files"] else ""
            lines.append(f"- [{m['type']}] {m['name']}{files}")
    return "\n".join(lines)


@server.tool()
def announcements(course: str = "", days: int = 14) -> str:
    """Posts in Bhanu's course announcement forums on SPeCTRUM from the last `days` days (default 14),
    newest first, with each post's date, title and text. It reads each course's Announcements forum
    and any forum a lecturer named for announcements. `course` is a code or part of a name; empty
    means every course. Use it for "any announcements?" and "what did the lecturer say?", and also when
    he asks whether a class is on, online or where: lecturers post changes here (online, cancelled,
    moved) that the timetable doesn't show. course_materials only lists a forum's name."""
    from moodle import MoodleError
    courses = dl._courses()
    if course:
        got = match_course(course)
        if isinstance(got, str):
            return got
        courses = {cid: code for cid, code in courses.items() if code == got[0]}
    if not courses:
        return "No course pages are set up in the twin's config."
    try:
        posts = announcement_posts(courses, days)
    except MoodleError as exc:
        return f"Couldn't read SPeCTRUM's forums just now: {exc}"
    where = f" in {next(iter(courses.values()))}" if course else ""
    if not posts:
        return f"No announcements{where} in the last {days} days."
    lines = [f"Announcements{where}, last {days} days, newest first:"]
    for at, code, forum, d in posts:
        text = post_text(d.get("message", ""))
        files = [a.get("filename") for a in d.get("attachments") or [] if a.get("filename")]
        subject = d.get("subject", "").strip()
        posted = datetime.fromtimestamp(at, timetable.LOCAL)
        days_named = [f'"{w}" = {posted + timedelta(days=n):%a %d %b}' for w, n in RELATIVE_DAYS
                      if re.search(rf"(?i)\b{w}\b", f"{subject} {text}")]
        lines.append(f"- {code}, {datetime.fromtimestamp(at, timetable.LOCAL):%a %d %b %H:%M}, "
                     f"{d.get('userfullname', '').strip(' .') or 'unknown'} in {forum!r}: {subject}"
                     + (f"{'' if subject[-1:] in '.!?' else '.'} {text[:700]}{'…' if len(text) > 700 else ''}"
                        if text else "")
                     + (f" (attached: {', '.join(files)})" if files else "")
                     + (f" [in this post {', '.join(days_named)}]" if days_named else ""))
    return "\n".join(lines)


def _activities(code: str, cid: int, fresh: bool = False) -> list[dict]:
    """The course's Attendance activities that have sessions (others belong to other class groups)."""
    return [a for a in moodle().attendance(cid, fresh=fresh) if dict(a["rows"]).get("Total number of sessions") != "0"]


def _summary(rows: dict) -> str:
    if "Taken sessions" not in rows:
        return "; ".join(f"{k}: {v}" for k, v in rows.items()) or "no summary shown"
    return (f"{rows['Taken sessions']} of {rows.get('Total number of sessions', '?')} sessions taken, "
            f"{rows.get('Points over taken sessions', '?')} points ({rows.get('Percentage over taken sessions', '?')} so far)")


@server.tool()
def attendance(course: str = "") -> str:
    """Bhanu's attendance totals on the university portal, per course: sessions taken, points and
    percentage, plus today's session and its status where SPeCTRUM lists one. `course` is a code or
    part of a name; empty means every course. For "was I marked today?" use attendance_today."""
    from moodle import MoodleError
    from common import config
    codes = [course] if course.strip() else list(config().get("courses", {}))
    lines, errors = [], []
    for c in codes:
        match = match_course(c)
        if isinstance(match, str):
            return match
        code, info = match
        cid = course_id(info)
        if not cid:
            continue
        try:
            acts = _activities(code, cid, fresh=True)
            remember_sessions(code, acts)
            for act in acts:
                today = "".join(f"; {s['when']}: {s['status'] or 'not marked yet'}" for s in act.get("sessions", []))
                lines.append(f"- {code} {info['name']} ({act['name']}): {_summary(dict(act['rows']))}{today}")
        except MoodleError as exc:
            errors.append(f"{code}: {exc}")
    if not lines and not errors:
        return "No Attendance activity with sessions" + (f" in {codes[0]}." if course.strip() else " in any course.")
    return "\n".join(lines + ([f"Couldn't read: {'; '.join(errors)}"] if errors else []))


@server.tool()
def attendance_today() -> str:
    """Whether Bhanu has been marked for each of today's classes, read live from SPeCTRUM: for each
    class in his timetable today, the session SPeCTRUM lists and its status (Present, Absent, Late,
    Excused) or "not marked yet". Use it for "was I marked?", "did my check-in go through?" or
    "check my attendance for today". Read-only: it never checks him in (that is mark_attendance)."""
    from moodle import MoodleError
    try:
        now = timetable.now()
        blocks = timetable.on_day(now)
    except RuntimeError as exc:
        return str(exc)
    if not blocks:
        return f"No classes today ({now:%A %d %b})."
    fetched: dict[str, list[dict] | str] = {}
    lines = []
    for b in blocks:
        head = f"{b.start:%H:%M}–{b.end:%H:%M} {b.code} {b.name.title()} {b.activity.lower()}"
        if b.activity == "LAB":
            lines.append(f"- {head}: labs are marked in person, not on SPeCTRUM.")
            continue
        match = match_course(b.code)
        if isinstance(match, str):
            lines.append(f"- {head}: not in the twin's course list.")
            continue
        code, info = match
        if code not in fetched:
            try:
                fetched[code] = _activities(code, course_id(info), fresh=True)
            except MoodleError as exc:
                fetched[code] = f"couldn't reach SPeCTRUM ({exc})"
        acts = fetched[code]
        if isinstance(acts, str):
            lines.append(f"- {head}: {acts}.")
            continue
        if not acts:
            lines.append(f"- {head}: no attendance on SPeCTRUM for this course.")
            continue
        remember_sessions(code, acts)
        s = session_for(b, acts)
        if s and s["status"]:
            lines.append(f"- {head}: {_status(s['status'])} on SPeCTRUM.")
            continue
        if s:
            state = "check-in is open" if s["open"] else "not marked yet"
            lines.append(f"- {head}: {state} on SPeCTRUM" + (" (class not started yet)." if now < b.start else "."))
            continue
        if now < b.start:
            lines.append(f"- {head}: hasn't started; SPeCTRUM lists no session for it yet.")
            continue
        # SPeCTRUM lists a session only around its own time; after that, use what was seen then.
        seen = remembered_session(code, b)
        if seen:
            lines.append(f"- {head}: {_status(seen['status'])} (as SPeCTRUM showed at {seen['seen'][-5:]}; "
                         f"it no longer lists the session).")
            continue
        lines.append(f"- {head}: {totals_verdict(b, acts)[1]}")
    return f"{now:%A %d %b}, as of {now:%H:%M}:\n" + "\n".join(lines)


def _status(status: str) -> str:
    return f"✓ {status}" if PRESENT.search(status) else status


def _snapshot(code: str, step: str, page: dict) -> str:
    SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    path = SNAPSHOTS / f"{time.strftime('%Y%m%d-%H%M%S')}-{code}-{step}.json"
    path.write_text(json.dumps(page, ensure_ascii=False, indent=1), encoding="utf-8")
    return str(path)


def _session_ids(page: dict) -> list[int]:
    text = page["html"] + page["javascript"] + page["otherdata"]
    return sorted({int(x) for x in re.findall(r"sessid['\"]?\s*[:=]\s*['\"]?(\d+)", text)})


def _statuses(html: str) -> list[tuple[int, str]]:
    """(status id, label) pairs offered on the check-in form: <ion-radio value="ID">Label</ion-radio>."""
    return [(int(v), " ".join(re.sub(r"<[^>]+>", " ", label).split())[:60])
            for v, label in re.findall(r"<ion-radio\b[^>]*\bvalue=\"(\d+)\"[^>]*>(.*?)</ion-radio>", html, re.S)]


def _form_messages(html: str) -> list[str]:
    """The plugin's message keys shown on a page ('subnetwrong', 'invalidstatus', ...)."""
    return re.findall(r"<span class=\"messages\">.*?plugin\.mod_attendance\.(\w+)", html, re.S)


_MESSAGES = {
    "subnetwrong": "SPeCTRUM only accepts this check-in from the university network",
    "incorrectpasswordshort": "the session needs a password from the lecturer",
    "attendance_no_status": "no status is available to choose right now",
    "invalidstatus": "SPeCTRUM refused the status (the check-in window may have closed)",
}


def _has_attendance(code: str) -> bool:
    """Whether the course has a SPeCTRUM attendance activity with sessions (True if unknown)."""
    match = match_course(code)
    if isinstance(match, str):
        return False
    try:
        return bool(_activities(code, course_id(match[1])))
    except Exception:
        return True


def _log(entry: dict) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}) + "\n")


@server.tool()
def mark_attendance(course: str = "") -> str:
    """Check Bhanu in now when he asks. Pass the course code if he names a class.
    An empty course uses the class currently running in his timetable.
    """
    try:
        running = timetable.in_progress()
    except RuntimeError as exc:
        return str(exc)
    if course.strip():
        want = match_course(course)
        if isinstance(want, str):
            return want
        named = [b for b in running if b.code == want[0]]
        others = [b for b in running if b.code != want[0] and b.activity != "LAB"]
        if not named and others:
            return (f"Not checked in: {want[0]} isn't running now. Running now: {others[0].line()}. If his "
                    f"\"here\" is about that class (see the last class reminder in the conversation), call "
                    f"mark_attendance again with course \"{others[0].code}\".")
        running = named
    elif len(running) > 1:
        # At 08:55 SIF1003 (08:00-09:00, no SPeCTRUM attendance) still runs while SIF1014 opens.
        running.sort(key=lambda b: (b.activity == "LAB", not _has_attendance(b.code)))
    if not running:
        try:
            upcoming = [b for b in timetable.classes() if b.start > timetable.now()][:1]
        except RuntimeError:
            upcoming = []
        nxt = f" Next: {upcoming[0].line()}." if upcoming else ""
        return ("Not checked in: none of your classes is running now"
                + (f" for {course}" if course.strip() else "") + ", and check-in only works during the class." + nxt)
    return check_in(running[0])


def check_in(block: timetable.ClassBlock, deadline: datetime | None = None) -> str:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.with_suffix(".lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        except OSError:
            return "Another attendance check-in is still in progress."
        return _check_in(block, deadline)


def checked_in(block: timetable.ClassBlock) -> bool:
    if not LOG.exists():
        return False
    start = block.start.isoformat()
    with LOG.open(encoding="utf-8") as log:
        for line in log:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("course") == block.code and entry.get("start") == start and entry.get("confirmed"):
                return True
    return False


def _check_in(block: timetable.ClassBlock, deadline: datetime | None) -> str:
    from moodle import MoodleError
    if block.activity == "LAB":
        return f"{block.code} is a lab ({block.location}); lab attendance is taken in person, not on SPeCTRUM."
    match = match_course(block.code)
    if isinstance(match, str):
        return f"{block.code} isn't in the twin's course list: {match}"
    code, info = match
    cid = course_id(info)
    try:
        if checked_in(block):
            return f"Already checked in on SPeCTRUM for {code}."
        acts = _activities(code, cid, fresh=True)
        session = session_for(block, acts) or remembered_session(code, block)
        if session and session["status"]:
            return f"SPeCTRUM already shows {session['status']} for {code}."
        if not acts:
            return f"{code} has no attendance activity on SPeCTRUM."
        if deadline is not None:
            if not session or not session["open"]:
                return f"{code}: SPeCTRUM has no open check-in for this class."
            acts = [act for act in acts if any(s is session for s in act["sessions"])]
        if not acts:
            return f"{code}: SPeCTRUM has no attendance activity for this class."
        snapshots, tried = [], []
        for act in acts:
            before = dict(act["rows"])
            view = moodle().attendance_view(cid, act["cmid"], fresh=True)
            snapshots.append(_snapshot(code, "view", view))
            session_ids = _session_ids(view)
            if deadline is not None and len(session_ids) > 1:
                return f"{code}: SPeCTRUM lists multiple possible check-ins for this class."
            for sessid in session_ids:
                # The app's "Submit attendance" button opens this form; submitting the chosen status
                # goes back through the view (mod_attendance classes/output/mobile.php).
                form = moodle().attendance_form(cid, act["cmid"], sessid)
                snapshots.append(_snapshot(code, f"form-{sessid}", form))
                options = _statuses(form["html"])
                notes = [_MESSAGES.get(m, m) for m in _form_messages(form["html"])]
                if 'name="studentpass"' in form["html"]:
                    notes.append(_MESSAGES["incorrectpasswordshort"])
                present = [sid for sid, label in options if PRESENT.search(label)]
                submitted = bool(present and 'name="studentpass"' not in form["html"])
                if submitted:
                    if deadline is not None and timetable.now() >= deadline:
                        return f"{code}: The automatic check-in window has ended."
                    try:
                        result = moodle().attendance_view(cid, act["cmid"], sessid=sessid, status=present[0])
                        snapshots.append(_snapshot(code, f"result-{sessid}", result))
                    except MoodleError as exc:
                        # A submit can fail after SPeCTRUM recorded it (GIG1003, 7 Dec 2026: no answer
                        # for 20 s). Look before sending it again, so it is never sent twice.
                        _log({"course": code, "start": block.start.isoformat(), "confirmed": False,
                              "sessid": sessid, "error": str(exc)})
                        time.sleep(3)
                        again = session_for(block, _activities(code, cid, fresh=True))
                        if not (again and again["status"]):
                            if deadline is not None and timetable.now() >= deadline:
                                return f"{code}: The automatic check-in window has ended (the first submit failed: {exc})."
                            result = moodle().attendance_view(cid, act["cmid"], sessid=sessid, status=present[0])
                            snapshots.append(_snapshot(code, f"result-{sessid}-retry", result))
                after = next((dict(a["rows"]) for a in moodle().attendance(cid, fresh=True)
                              if a["cmid"] == act["cmid"]), {})
                changed = after.get("Points over taken sessions") != before.get("Points over taken sessions") \
                    or after.get("Taken sessions") != before.get("Taken sessions")
                confirmed = submitted and bool(after) and changed
                _log({"course": code, "start": block.start.isoformat(), "confirmed": confirmed,
                      "cmid": act["cmid"], "sessid": sessid, "options": options,
                      "status": present[0] if present else None, "changed": changed, "before": before, "after": after})
                if confirmed:
                    return (f"Checked in on SPeCTRUM for {code} {info['name']} ({block.start:%H:%M}–{block.end:%H:%M}): "
                            f"now {_summary(after)}.")
                tried.append(f"session {sessid} (status options: {', '.join(l for _, l in options) or 'none'}"
                             + (f"; {'; '.join(notes)}" if notes else "") + ")")
        if not tried:
            return (f"SPeCTRUM shows no open check-in for {code} right now; the lecturer may not have opened it "
                    f"yet. Try again in a few minutes. (Saved the page for Claude Code: {snapshots[-1]})")
        # Totals can lag the check-in: GIG1003 got this reply and later showed Present (Oct 2026).
        return (f"Tried to check in for {code} ({'; '.join(tried)}), but SPeCTRUM's totals didn't change yet, so "
                f"it may not have been recorded. Call attendance_today to confirm before telling Bhanu it failed. "
                f"(Saved pages: {SNAPSHOTS})")
    except MoodleError as exc:
        return f"Couldn't reach SPeCTRUM for {code}: {exc}. Check in yourself if you can."


if __name__ == "__main__":
    server.run("stdio")
