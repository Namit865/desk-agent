import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# The files service: started at login (or by the agent), it keeps two things going while the
# computer is on, each only when it is turned on:
#   tidying     new downloads are named from what is in them and filed (tools/tidy.py)
#   the index   new and changed files are read, so ask_files and find_files know them
#               (tools/file_index.py); the reading runs in its own process, so the search
#               model's memory is given back when it is done
# With both off it stops. Run on its own, so it finds the project itself.
base_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(base_dir))
os.chdir(base_dir)

from tools import file_index, tidy
from tools.background import FILES, take_lock

CHECK_EVERY = 15        # seconds between looks at Downloads
RESCAN_EVERY = 300      # seconds between looks for new or changed files in the indexed folders

def log(message):
    with open(FILES["log"], "a", encoding="utf-8") as file:
        file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")

def start_update():
    with open(FILES["log"], "a") as output:
        return subprocess.Popen([sys.executable, "-m", "tools.file_index", "update"], cwd=base_dir,
                                stdin=subprocess.DEVNULL, stdout=output, stderr=output)

def main():
    lock = take_lock(FILES["lock"])

    if lock is None:
        return  # another copy is already running

    log("files service started")
    reader, last_scan = None, 0.0

    while True:
        reading = reader is not None and reader.poll() is None
        tidying, indexing = tidy.has_work(), file_index.is_on()

        if not tidying and not indexing and not reading:
            log("tidying and reading files are both off: stopping")
            return

        moved = []

        if tidying:
            try:
                moved = tidy.tidy_new(log)
            except Exception as e:
                log(f"tidying failed: {e}")

        # a moved file keeps what was read, but its new place has to be written down; the agent's
        # "update now" is only taken when it can be done, so it is not lost while reading
        if indexing and not reading and (moved or file_index.update_asked() or time.monotonic() - last_scan >= RESCAN_EVERY):
            last_scan = time.monotonic()

            try:
                if file_index.has_changes():
                    reader = start_update()
            except Exception as e:
                log(f"could not look for changed files: {e}")

        time.sleep(CHECK_EVERY)

if __name__ == "__main__":
    main()
