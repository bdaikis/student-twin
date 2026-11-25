"""New course files (2026-11-21), run every 3 hours from 07:00 to 22:00 by Hermes's scheduler with no
model call; whatever this prints is sent to Bhanu on Telegram, so it prints only when something new
was saved.

    hermes cron create "0 7-22/3 * * *" --no-agent --script course_files_watch.py --deliver telegram --name course-files

Lecturers post new notes on SPeCTRUM each week. Each run saves what is new into his course folder,
in the subfolder named after the SPeCTRUM section it was posted in ("Chapter 4 : Matrices" becomes
"Chapter 4 - Matrices"), which is made the first time a topic appears. The rules are
download_course_files' own (course_files.fetch_new): notes and slides only, never videos, GIG1003
left out, nothing fetched twice, even after he has moved a file elsewhere under the course root.
"""
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mcp_servers"))

import course_files as cf  # noqa: E402

SHOW = 6  # file names listed per folder; the rest are counted


def message(result: dict) -> str:
    groups = defaultdict(list)
    new_folders = set()
    for _code, dest, new_folder in result["saved"]:
        groups[dest.parent].append(dest.name)
        if new_folder:
            new_folders.add(dest.parent)
    if not groups:
        return ""
    n = len(result["saved"])
    lines = [f"New on SPeCTRUM: {n} file{'s' if n > 1 else ''} saved to your course folders."]
    for folder, names in groups.items():
        where = " › ".join(folder.relative_to(cf.root()).parts)
        shown = ", ".join(names[:SHOW]) + (f" and {len(names) - SHOW} more" if len(names) > SHOW else "")
        lines.append(f"• {where}{' (new folder)' if folder in new_folders else ''}: {shown}")
    if result["waiting"]:
        lines.append(f"{result['waiting']} more wait for the next run, to keep each run under {cf.ASK_ABOVE_MB} MB.")
    return "\n".join(lines)


def main() -> None:
    result = cf.fetch_new()
    for line in result["failed"]:
        print(f"course-files: couldn't fetch {line}", file=sys.stderr)  # logged, not sent
    text = message(result)
    if text:
        print(text)


if __name__ == "__main__":
    main()
