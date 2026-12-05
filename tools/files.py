import os
from pathlib import Path
import platform
import re
import subprocess

from tools import outputs

MAX_RESULTS = 30
MAX_DEPTH = 6
SKIP_DIRS = {"Library","node_modules","__pycache__","venv","site-packages","Applications"}

IMAGES = [".jpg", ".jpeg", ".png", ".heic", ".gif", ".webp", ".tiff", ".bmp"]
AUDIO = [".mp3", ".m4a", ".wav", ".aac", ".ogg", ".opus", ".flac"]
VIDEOS = [".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"]
# a type the user says ("the pdf abc", "word file abc", "latest photo") limits the search to that type
KIND_WORDS = {
    "pdf": [".pdf"], "word": [".docx", ".doc"], "docx": [".docx"], "doc": [".doc"],
    "excel": [".xlsx", ".xls", ".csv"], "xlsx": [".xlsx"], "csv": [".csv"],
    "powerpoint": [".pptx", ".ppt"], "pptx": [".pptx"], "ppt": [".ppt"],
    "pages": [".pages"], "keynote": [".key"],
    "image": IMAGES, "photo": IMAGES, "picture": IMAGES, "pic": IMAGES,
    "jpg": [".jpg", ".jpeg"], "jpeg": [".jpg", ".jpeg"], "png": [".png"], "heic": [".heic"],
    "video": VIDEOS, "mp4": [".mp4"], "mov": [".mov"],
    "audio": AUDIO, "song": AUDIO, "mp3": [".mp3"],
    "zip": [".zip"], "txt": [".txt"],
}
# "my latest download", "the last pdf", "newest screenshot": no name, just the newest file
NEWEST = {"latest", "last", "newest", "recent", "recently", "just", "new"}
FOLDERS = {"download": "Downloads", "downloads": "Downloads", "downloaded": "Downloads", "desktop": "Desktop", "documents": "Documents"}
SCREENSHOTS = {"screenshot", "screenshots", "ss"}
NEWEST_FILLER = {"file", "files", "my", "the", "one", "i", "a", "in", "from", "on", "that", "this", "images", "photos", "pictures", "pics"}

def known_places():
    home = Path.home()
    system = platform.system()

    places = {
        "downloads" : home / "Downloads",
        "documents" : home / "Documents",
        "desktop" : home / "Desktop",
        "music" : home / "Music",
        "pictures" : home / "Pictures",
        "home" : home,
    }

    if system == "Darwin":
        places["movies"] = home / "Movies"
        places["applications"] = Path("/Applications")
    elif system == "Windows":
        places["videos"] = home / "Videos"

    return places

def clean_path(name):
    cleaned =  name.strip().lower().strip(".,!?")
    filler = ("folder","directory","location","path","my","the","open")

    return " ".join(word for word in cleaned.split() if word not in filler)

def open_in_explorer(path):
    system = platform.system()

    if system == "Windows":
        os.startfile(path)
    elif system == "Darwin":
        subprocess.run(['open',str(path)],check=False)
    else:
        subprocess.run(['xdg-open',str(path)],check=False)

def open_file(name):
    cleaned = clean_path(name)
    places = known_places()

    if cleaned in places:
        path = places[cleaned]

        if not path.exists():
            return f"no such file or directory: {path}"

        open_in_explorer(path)
        return f"opened {path}"

    direct = Path(name).expanduser()

    if direct.exists():
        open_in_explorer(direct)
        return f"opened {direct}"

    return ambiguous_answer(cleaned)


def keep_directories(lines):
    paths = []

    for line in lines:
        path = Path(line)

        if path.is_dir():
            paths.append(path)

        if len(paths) >= MAX_RESULTS:
            break

    return paths

def spotlight_lines(name):
    home = str(Path.home())
    command = ["mdfind", "-onlyin", home, "-name", name]

    try:
        return subprocess.run(command,capture_output=True,text=True,timeout = 5).stdout.splitlines()
    except subprocess.TimeoutExpired:
        return []

def spotlight_search(name):
    return keep_directories(spotlight_lines(name))

def walk_home():
    home = Path.home()

    for root, dirs, files in os.walk(home):
        depth = len(Path(root).relative_to(home).parts)

        # dirs[:] = ... prunes in place, which is what makes os.walk skip them
        if depth >= MAX_DEPTH:
            dirs[:] = []
            continue

        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]

        yield root, dirs, files

def walk_search(name):
    name = name.lower()
    paths = []

    for root, dirs, _ in walk_home():
        for d in dirs:
            if name in d.lower():
                paths.append(Path(root) / d)

                if len(paths) >= MAX_RESULTS:
                    return paths

    return paths

def candidate_finder(name):
    if platform.system() == "Darwin":
        paths = spotlight_search(name)

        if paths:
            return paths

    return walk_search(name)

def candidate_ranker(name,paths,use_stem=False):
    name = name.lower()

    def sort_key(path):
        # files compare by stem so "resume" exactly matches resume.pdf
        label = name_key(path.stem) if use_stem else path.name.lower()
        exact = 0 if label == name else 1
        depth = len(path.parts)

        try:
            recent = -path.stat().st_mtime
        except OSError:
            recent = 0

        return (exact,depth,recent)

    return sorted(paths,key=sort_key)

def ambiguous_answer(name):
    paths = candidate_finder(name)

    if not paths:
        return f"no such file or directory: {name}"
    
    ranking = candidate_ranker(name,paths)

    if len(ranking) == 1:
        open_in_explorer(ranking[0])
        return f"opened {ranking[0]}"

    exact = [path for path in ranking if path.name.lower() == name.lower()]

    if len(exact) == 1:
        open_in_explorer(exact[0])
        return f"opened {exact[0]}"

    if len(exact) > 1:
        return f"Found multiple exact matches:\n" + '\n'.join(str(path) for path in exact)
    
    return f"Found no exact match, did you mean: \n" + '\n'.join(str(path) for path in ranking)

def name_key(text):
    # "long_notes", "long-notes" and "long notes" are the same name when spoken
    return " ".join(re.split(r"[\s_\-]+", text.lower())).strip()

def clean_file_name(name,extensions):
    cleaned = name.strip().lower().strip(".,!?")

    for ext in extensions:
        if cleaned.endswith(ext):
            cleaned = cleaned[:-len(ext)]
            break

    # "resume pdf" / "my report document" -> "resume" / "report"
    filler = {"file","the","my","document"} | {ext.lstrip(".") for ext in extensions}

    return name_key(" ".join(word for word in cleaned.split() if word not in filler))

def keep_files(lines,extensions):
    paths = []

    for line in lines:
        path = Path(line)

        if path.is_file() and path.suffix.lower() in extensions:
            paths.append(path)

        if len(paths) >= MAX_RESULTS:
            break

    return paths

def walk_file_search(name,extensions):
    paths = []

    for root, _, files in walk_home():
        for f in files:
            path = Path(root) / f

            if name in name_key(path.stem) and path.suffix.lower() in extensions:
                paths.append(path)

                if len(paths) >= MAX_RESULTS:
                    return paths

    return paths

def prefer_extension(paths,extensions):
    # report.pdf next to its converted report.docx is one document: keep the extension listed first
    best = {}

    for path in paths:
        key = path.with_suffix("")

        if key not in best or extensions.index(path.suffix.lower()) < extensions.index(best[key].suffix.lower()):
            best[key] = path

    return [path for path in paths if best[path.with_suffix("")] == path]

# "that file" or "it" as a file name: the last file a tool made, found or worked on
THAT_FILE = {"it", "that", "this", "that file", "this file", "the file", "same file", "the same file", "that one",
             "this one", "previous file", "last file", "the previous file", "the last file"}

def typed_path(name):
    # a path said or pasted: "/Users/namit/Downloads/windows\ data/x.numbers" (a Terminal copy,
    # spaces escaped), "~/Desktop/a.pdf", or "downloads/windows data/backpass/Rni/november_rni",
    # where a known place or one of your folders starts it; None when the name is not a path
    # ("invoice 12/03" is a name with a date in it)
    text = name.strip().strip("'\"")
    text = re.sub(r"\\([ ()'&\[\]])", r"\1", text)

    if "/" not in text and not re.match(r"^[A-Za-z]:\\", text):
        return None

    path = Path.home() / text[2:] if text.startswith("~/") else Path(text)

    if path.is_absolute():
        return path

    first, *rest = Path(text).parts
    place = known_places().get(first.lower())

    if place:
        return place.joinpath(*rest)

    # "windows data/backpass/..." with the folder in your home, Downloads, Desktop or Documents
    for base in (Path.home(), Path.home() / "Downloads", Path.home() / "Desktop", Path.home() / "Documents"):
        if not follow(base / first)[1]:
            return base / text

    return None

def follow(path):
    # the path walked one folder at a time, ignoring upper or lower case ("Rni" finds "RNI");
    # (where it got to, the parts it could not find)
    if path.exists():
        return path, []

    parts = path.parts
    at = Path(parts[0])

    for n, part in enumerate(parts[1:], 1):
        exact = at / part

        if exact.exists():
            at = exact
            continue

        try:
            same = [child for child in at.iterdir() if child.name.lower() == part.lower()]
        except OSError:
            same = []

        if not same:
            return at, list(parts[n:])

        at = same[0]

    return at, []

def resolve_path(path, extensions):
    # (file, None) or (None, message) for a path; the file's type can be left off
    at, missing = follow(path)

    if not missing:
        if at.is_dir():
            return None, f"{at} is a folder, not a file: tell me which file in it."

        if at.suffix.lower() in extensions:
            return at, None

        kinds = ", ".join(e.lstrip(".") for e in extensions[:8]) + (", ..." if len(extensions) > 8 else "")
        return None, f"{at.name} is not a type I can use here ({kinds})."

    if len(missing) > 1 or not at.is_dir():
        return None, f"There is no folder '{missing[0]}' in {at}."

    # only the file's own name is left: "november_rni" is november_rni.numbers
    wanted = missing[0] if missing else ""
    files = [child for child in at.iterdir() if child.is_file() and child.suffix.lower() in extensions
             and (child.stem.lower() == wanted.lower() or child.name.lower() == wanted.lower())]

    if len(files) == 1:
        return files[0], None

    if len(files) > 1:
        return None, "Found that name in more than one type, which one?\n" + "\n".join(str(file) for file in files)

    close = [child.name for child in at.iterdir() if child.is_file() and wanted.lower()[:4] in child.name.lower()][:5]

    return None, f"There is no file called '{wanted}' in {at}." + (f" There is: {', '.join(close)}." if close else "")

def free_path(path):
    # never overwrite: resume.docx -> resume (1).docx -> resume (2).docx
    candidate = path
    n = 1

    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1

    return candidate

def given_path(name, extensions):
    # a full path, as an earlier step of a chain passes it: (path, None), (None, why it does not
    # fit), or None when the name is not a full path to a file
    direct = Path(str(name).strip()).expanduser()

    if not direct.is_absolute() or not direct.is_file():
        return None

    if direct.suffix.lower() in extensions:
        return direct, None

    return None, f"{direct.name} is not a {' / '.join(ext.lstrip('.') for ext in extensions[:6])} file"

def screenshot_folder():
    # macOS saves screenshots on the Desktop unless the user chose another folder
    if platform.system() == "Darwin":
        chosen = subprocess.run(["defaults", "read", "com.apple.screencapture", "location"], capture_output=True, text=True).stdout.strip()

        if chosen and Path(chosen).expanduser().is_dir():
            return Path(chosen).expanduser()

    return Path.home() / ("Pictures/Screenshots" if platform.system() == "Windows" else "Desktop")

def newest_file(said, extensions):
    # (path, None) or (None, why not); said is the request's words in lower case
    from tools.tidy import FOLDER_NAMES

    screenshot = bool(set(said) & SCREENSHOTS)
    named_folder = [FOLDERS[word] for word in said if word in FOLDERS]
    folder = Path.home() / named_folder[0] if named_folder else (screenshot_folder() if screenshot else Path.home() / "Downloads")
    types = ([ext for ext in extensions if ext in IMAGES] or extensions) if screenshot else extensions
    places = [folder]

    # tidying Downloads files new downloads into Bills, Tickets...: still downloads
    if folder == Path.home() / "Downloads":
        places += [folder / name for name in FOLDER_NAMES]

    files = []

    for place in places:
        try:
            files += [f for f in place.iterdir() if f.is_file() and f.suffix.lower() in types and not f.name.startswith(".")
                      and (not screenshot or f.name.lower().startswith(("screenshot", "screen shot")))]
        except OSError:
            continue

    if not files:
        return None, f"There is no {'screenshot' if screenshot else 'file of that kind'} in {folder}."

    return max(files, key=lambda f: f.stat().st_mtime), None

def newest_asked(name, extensions):
    # "latest download", "my newest screenshot", "the last pdf": (path, message) for the newest such
    # file; None when the words also name a file ("latest report" may be a file called that)
    said = [word.lower().strip(".,!?") for word in str(name).split()]

    if not set(said) & (NEWEST | SCREENSHOTS):
        return None

    named = [word for word in said if word not in NEWEST | SCREENSHOTS | set(FOLDERS) | set(KIND_WORDS) | NEWEST_FILLER]

    if named:
        return None

    kinds = [ext for word in said for ext in KIND_WORDS.get(word, [])]

    return newest_file(said, [ext for ext in extensions if ext in kinds] or extensions)

def resolve_file(name,extensions):
    # returns (path, None) when one file is clearly meant, else (None, message for the user)
    path, message = find_file_path(name, extensions)

    if path is not None:
        outputs.used(path)

    return path, message

def find_file_path(name,extensions):
    words = " ".join(name.lower().strip(".,!?").split())

    if words in THAT_FILE:
        last = outputs.last_file()

        if last is not None and last.suffix.lower() in extensions:
            return last, None

        return None, "Which file do you mean? Say its name, or where it is (like: downloads/folder/name)."

    path = typed_path(name)

    if path is not None:
        return resolve_path(path, extensions)

    direct = Path(name.strip()).expanduser()

    if direct.is_file() and direct.suffix.lower() in extensions:
        return direct, None

    newest = newest_asked(name, extensions)

    if newest is not None:
        return newest

    # "abc.docx" means the Word file even when abc.pdf sits next to it
    if direct.suffix.lower() in extensions:
        extensions = [direct.suffix.lower()]

    stem = clean_file_name(name,extensions)

    if not stem:
        return None, "Tell me the file name."

    paths = []

    if platform.system() == "Darwin":
        paths = keep_files(spotlight_lines(stem),extensions)

    if not paths:
        paths = walk_file_search(stem,extensions)

    if not paths:
        return None, f"I couldn't find a file called '{stem}'. Tell me where it is, like: downloads/folder/{stem}"

    ranking = prefer_extension(candidate_ranker(stem,paths,use_stem=True),extensions)

    if len(ranking) == 1:
        return ranking[0], None

    exact = [path for path in ranking if name_key(path.stem) == stem]

    if len(exact) == 1:
        return exact[0], None

    if len(exact) > 1:
        return None, "Found multiple files with that name, which one?\n" + '\n'.join(str(path) for path in exact[:5])

    return None, "Found no exact match, did you mean:\n" + '\n'.join(str(path) for path in ranking[:5])

if __name__ == "__main__":
    question = "open pictures"

    result = open_file(question)
    print(result)