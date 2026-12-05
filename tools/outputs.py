from pathlib import Path

base_dir = Path(__file__).parent.parent

# Files the tools make (an edited picture, a converted pdf) or find (the rent agreement), newest
# last. A chain hands the file one step made to the next step, and "send it to harsh" right after
# "convert resume to pdf" means the file just made: the file itself, never a guess from its name.
# Files desk-agent makes are also listed on disk, so tidying Downloads leaves them where they are.

MADE_LOG = base_dir / "data" / "made_files.txt"
KEEP_MADE = 500         # most recent files remembered on disk

recent = []             # this run of desk-agent only: what each tool gave back
seen = []               # every file a tool made, found or worked on, in order: what "it" means

def record(paths, made=True):
    paths = [Path(path) for path in (paths if isinstance(paths, (list, tuple)) else [paths])]
    recent.extend(paths)
    seen.extend(paths)

    if not made or not paths:
        return

    MADE_LOG.parent.mkdir(exist_ok=True)
    listed = MADE_LOG.read_text(encoding="utf-8").splitlines() if MADE_LOG.exists() else []
    listed += [str(path) for path in paths]
    MADE_LOG.write_text("\n".join(listed[-KEEP_MADE:]) + "\n", encoding="utf-8")

def used(path):
    # a file a tool started from (the .numbers file it converted): "convert that file" means it
    # when the conversion failed, but it is no step's result, so a chain never hands it on
    seen.append(Path(path))

def last_file():
    # the newest file made, found or worked on that is still there
    for path in reversed(seen):
        if path.exists():
            return path

    return None

def made_by_desk_agent():
    try:
        return set(MADE_LOG.read_text(encoding="utf-8").splitlines())
    except OSError:
        return set()
