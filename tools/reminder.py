from pathlib import Path
from contextlib import closing
from datetime import datetime, timedelta
import sqlite3

from tools import background
from tools.background import REMINDERS

base_dir = Path(__file__).parent.parent

# Reminders live in a small database and one background service shows them when they are
# due. The service starts at login, so a reminder still shows after a restart, and one that
# fell due while the computer was off shows as missed when it is back on.

DATA = base_dir / "data"
DB_PATH = DATA / "reminders.db"
OLD_LIST = DATA / "reminders.txt"
LOCK_PATH = REMINDERS["lock"]
LOG_PATH = REMINDERS["log"]
FORMAT = "%Y-%m-%d %H:%M:%S"
GRACE = timedelta(minutes=1)    # a "when" this close to now still counts as now

def connect():
    DATA.mkdir(exist_ok=True)
    # timeout: the agent and the service may write at the same moment; wait instead of failing
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY, due TEXT NOT NULL, text TEXT NOT NULL, shown TEXT)")
    import_old_list(db)
    return db

def import_old_list(db):
    # reminders saved before the database: past ones were already scheduled the old way
    if not OLD_LIST.exists():
        return

    with db:
        # one process imports; the other waits here, then finds the file gone
        db.execute("BEGIN IMMEDIATE")

        if not OLD_LIST.exists():
            return

        now = datetime.now()
        rows = set()  # a set drops lines saved twice

        for line in OLD_LIST.read_text(encoding="utf-8", errors="replace").splitlines():
            when, sep, text = line.strip().partition(" | ")

            try:
                due = datetime.strptime(when, FORMAT)
            except ValueError:
                continue

            if sep:
                rows.add((when, text, when if due < now else None))

        db.executemany("INSERT INTO reminders (due, text, shown) VALUES (?, ?, ?)", sorted(rows))
        OLD_LIST.rename(OLD_LIST.with_name("reminders.txt.imported"))

def set_reminder(text,when):
    due = datetime.strptime(when, FORMAT)

    if due < datetime.now() - GRACE:
        return f"{when} has already passed, tell me a time in the future"

    with closing(connect()) as db, db:
        db.execute("INSERT INTO reminders (due, text) VALUES (?, ?)", (due.strftime(FORMAT), text))

    keep_service_running()

    return f"Reminder set for {when}: {text} successfully"

def pending():
    with closing(connect()) as db:
        rows = db.execute("SELECT id, due, text FROM reminders WHERE shown IS NULL ORDER BY due").fetchall()

    return [(rid, datetime.strptime(due, FORMAT), text) for rid, due, text in rows]

def list_reminders():
    upcoming = pending()

    if not upcoming:
        return "No upcoming reminders"

    now = datetime.now()

    return "Upcoming reminders:\n" + "\n".join(f"- {due:%Y-%m-%d %H:%M} | {text}" + (" (overdue)" if due < now else "") for _, due, text in upcoming)

def due_reminders(now):
    return [row for row in pending() if row[1] <= now]

def mark_shown(rid, when):
    with closing(connect()) as db, db:
        db.execute("UPDATE reminders SET shown = ? WHERE id = ?", (when.strftime(FORMAT), rid))

def show_reminder(text):
    background.notify(f"Reminder: {text}")

    return f"Reminder shown: {text}"

def take_lock(path=LOCK_PATH):
    return background.take_lock(path)

def service_running():
    return background.running(REMINDERS)

def keep_service_running():
    # starting the service, and at every login (tools/background.py)
    background.keep_running(REMINDERS)
