from pathlib import Path

base_dir = Path(__file__).parent.parent

# Files the tools make (an edited picture, a converted pdf) or find (the rent agreement), newest
# last. A chain hands the file one step made to the next step, and "send it to harsh" right after
# "convert resume to pdf" means the file just made: the file itself, never a guess from its name.
# Files desk-agent makes are also listed on disk, so tidying Downloads leaves them where they are.

MADE_LOG = base_dir / "data" / "made_files.txt"
KEEP_MADE = 500         # most recent files remembered on disk

recent = []             # this run of desk-agent only

def record(paths, made=True):
    paths = [Path(path) for path in (paths if isinstance(paths, (list, tuple)) else [paths])]
    recent.extend(paths)

    if not made or not paths:
        return

    MADE_LOG.parent.mkdir(exist_ok=True)
    listed = MADE_LOG.read_text(encoding="utf-8").splitlines() if MADE_LOG.exists() else []
    listed += [str(path) for path in paths]
    MADE_LOG.write_text("\n".join(listed[-KEEP_MADE:]) + "\n", encoding="utf-8")

def last_file():
    # the newest file made or found that is still there
    for path in reversed(recent):
        if path.exists():
            return path

    return None

def made_by_desk_agent():
    try:
        return set(MADE_LOG.read_text(encoding="utf-8").splitlines())
    except OSError:
        return set()
