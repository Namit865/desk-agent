from contextlib import closing
from datetime import datetime
from pathlib import Path
import json
import os
import sqlite3
import sys
import unicodedata

import numpy as np

from tools.background import take_lock
from tools.file_text import READABLE, read_pages
from tools.files import name_key

base_dir = Path(__file__).resolve().parent.parent

# Your own files, searchable by what they say. The index reads every document, PDF, spreadsheet
# and picture in the chosen folders (OCR for pictures and scans), cuts the text into passages of
# a few lines, and keeps two things for each passage:
#   meaning   an embedding: 1024 numbers from a multilingual model (bge-m3) that runs on this
#             computer. Passages that mean the same thing get similar numbers in any language, so
#             "property tax receipt" finds "મિલકત વેરો પહોંચ" and "bijli ka bill" an Electricity Bill
#   words     SQLite's full-text search (FTS5), ranked with BM25, the classic search-engine score,
#             for exact words: a PNR, an invoice number, a name
# A passage's score is its meaning score plus a small bonus for the words it shares with the
# question. The bonus settles near ties and finds exact numbers, but it is too small to hide a
# passage in another language, whose words full-text search cannot see at all.
# The files service (tools/files_service.py) keeps it up to date: a new or changed file is read
# again, a moved or renamed file keeps what was read, a deleted one is forgotten.

DATA = base_dir / "data"
DB_PATH = DATA / "file_index.db"
SETTINGS_PATH = DATA / "file_index.json"
LOCK_PATH = DATA / "file_index.lock"            # held while an update reads files
UPDATE_FLAG = DATA / "file_index.update"        # the agent leaves this file to ask for an update now
MODEL = os.environ.get("EMBED_MODEL", "BAAI/bge-m3")
FOLDERS = ["~/Downloads", "~/Documents", "~/Desktop"]
PASSAGE_CHARS = 800     # a few lines: small enough that a passage is about one thing
MAX_TOKENS = 1024       # of a passage, the most the model reads
BATCH = 16              # passages given to the model at once
MAX_FILE_MB = 100
MAX_FILES = 20000
MAX_DEPTH = 8
SKIP_DIRS = {"Library", "node_modules", "__pycache__", "venv", "site-packages", "Applications"}
# folders that are really one thing: an app, a photo library, a code project's history
BUNDLES = (".app", ".photoslibrary", ".bundle", ".framework", ".xcodeproj", ".git")
DATALESS = 0x40000000   # macOS: an iCloud file not kept on this Mac; reading it would download it
WORDS = 0.1             # the most shared words add to a meaning score (cosine similarity, about 0.3 to 0.8)
POOL = 200              # passages taken from each ranking before scoring them together
STOPWORDS = set("""a an and are as at be by can do does for from how i in is it its me my of on or should the this
to was what when where which who why will with you your about into than then that there these they find show file
files photo picture image document pdf did much many get got give any all some our we us please""".split())

_model = None
_vectors = {"key": None}

# ---- settings: which folders, on or off ----

def settings():
    values = {"on": False, "folders": FOLDERS}

    try:
        values.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass

    return values

def save_settings(**changes):
    values = settings()
    values.update(changes)
    DATA.mkdir(exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(values, indent=2), encoding="utf-8")

def is_on():
    return settings()["on"] is True

def folders():
    return [Path(folder).expanduser() for folder in settings()["folders"]]

def ask_for_update():
    DATA.mkdir(exist_ok=True)
    UPDATE_FLAG.touch()

def update_asked():
    # True once: the flag is taken away when it is seen
    if not UPDATE_FLAG.exists():
        return False

    UPDATE_FLAG.unlink(missing_ok=True)
    return True

def updating():
    handle = take_lock(LOCK_PATH)

    if handle is None:
        return True

    handle.close()
    return False

# ---- the database ----

def connect():
    DATA.mkdir(exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=30)
    # the service writes while the agent searches: write-ahead logging lets both go on
    db.execute("PRAGMA journal_mode=WAL")
    # "L* N* Co M*": the vowel signs of Gujarati and Hindi are part of a word, not a gap in it
    db.executescript("""
        CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, size INTEGER, mtime REAL, status TEXT, error TEXT, passages INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS passages (id INTEGER PRIMARY KEY, path TEXT NOT NULL, place TEXT, text TEXT NOT NULL, vector BLOB NOT NULL);
        CREATE INDEX IF NOT EXISTS passages_path ON passages(path);
        CREATE VIRTUAL TABLE IF NOT EXISTS passage_words USING fts5(name, text, tokenize="unicode61 categories 'L* N* Co M*' remove_diacritics 2");
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
    """)
    return db

def meta(db, key, default=None):
    row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else default

def set_meta(db, key, value):
    db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value)))

def forget_passages(db, path):
    db.execute("DELETE FROM passage_words WHERE rowid IN (SELECT id FROM passages WHERE path = ?)", (path,))
    db.execute("DELETE FROM passages WHERE path = ?", (path,))

def forget(db, path):
    forget_passages(db, path)
    db.execute("DELETE FROM files WHERE path = ?", (path,))

# ---- finding what to read ----

def scan():
    # ({path: (size, modified time)} of every file to read, [folders the computer would not let us read])
    found, blocked = {}, []

    for folder in folders():
        if not folder.is_dir():
            continue

        def refused(error, folder=folder):
            if isinstance(error, PermissionError) and str(folder) not in blocked:
                blocked.append(str(folder))

        for root, dirs, files in os.walk(folder, onerror=refused):
            depth = len(Path(root).relative_to(folder).parts)
            # dirs[:] = ... prunes in place, which is what makes os.walk skip them
            dirs[:] = [] if depth >= MAX_DEPTH else [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".") and not d.endswith(BUNDLES)]

            for name in files:
                path = Path(root) / name

                # "~$report.docx" is Word's lock file while report.docx is open
                if name.startswith((".", "~$")) or path.suffix.lower() not in READABLE:
                    continue

                try:
                    stat = path.stat()
                except OSError:
                    continue

                if not 0 < stat.st_size <= MAX_FILE_MB * 1024 ** 2 or getattr(stat, "st_flags", 0) & DATALESS:
                    continue

                found[str(path)] = (stat.st_size, stat.st_mtime)

                if len(found) >= MAX_FILES:
                    return found, blocked

    return found, blocked

def has_changes():
    # cheap: no model, no reading; the files service asks this before starting an update
    found, blocked = scan()

    with closing(connect()) as db:
        with db:
            set_meta(db, "blocked", blocked)

        known = {path: (size, mtime) for path, size, mtime in db.execute("SELECT path, size, mtime FROM files")}
        waiting = db.execute("SELECT count(*) FROM files WHERE status = 'waiting'").fetchone()[0]

    return waiting > 0 or found != known

# ---- reading files into passages ----

def split_long(line):
    # a paragraph longer than a passage is cut at a sentence end, else at a space
    pieces = []

    while len(line) > PASSAGE_CHARS:
        cut = max(line.rfind(". ", 0, PASSAGE_CHARS), line.rfind("। ", 0, PASSAGE_CHARS)) + 1

        if cut < PASSAGE_CHARS // 2:
            cut = line.rfind(" ", 0, PASSAGE_CHARS)

        if cut <= 0:
            cut = PASSAGE_CHARS

        pieces.append(line[:cut].strip())
        line = line[cut:].strip()

    return pieces + ([line] if line else [])

def passages(pages):
    # [(where, text)]: lines joined into passages of about PASSAGE_CHARS, cut between lines. A
    # passage starts with the last line of the one before (when it is short), so a fact split
    # over two lines is still whole in one of them
    found = []

    for where, lines in pages:
        current = []

        for line in (piece for line in lines for piece in split_long(line)):
            if current and len("\n".join(current)) + len(line) > PASSAGE_CHARS:
                found.append((where, "\n".join(current)))
                current = current[-1:] if len(current[-1]) < PASSAGE_CHARS // 4 else []

            current.append(line)

        if current:
            found.append((where, "\n".join(current)))

    return found

def load_model():
    # the embedding model, loaded once: on the Mac's GPU (Metal) or an Nvidia GPU when there is one
    global _model

    if _model is None:
        os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
        os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
        # bge-m3 comes as pytorch_model.bin; without this, every load asks the Hub about a converted copy
        os.environ.setdefault("DISABLE_SAFETENSORS_CONVERSION", "1")
        import torch
        from transformers import AutoModel, AutoTokenizer
        from transformers.utils import logging as hf_logging

        hf_logging.set_verbosity_error()
        hf_logging.disable_progress_bar()
        device = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"
        # half precision on a GPU: half the memory, and the scores barely move
        dtype = torch.float32 if device == "cpu" else torch.float16

        try:
            # already downloaded: no question to the internet
            tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
            model = AutoModel.from_pretrained(MODEL, local_files_only=True, dtype=dtype)
        except (OSError, ValueError):
            print(f"Downloading the search model {MODEL} (about 2 GB, only once)...", flush=True)
            tokenizer = AutoTokenizer.from_pretrained(MODEL)
            model = AutoModel.from_pretrained(MODEL, dtype=dtype)

        _model = (tokenizer, model.to(device).eval(), device)

    return _model

def embed(texts, query=False):
    # one vector per text, of length 1, so a dot product of two is their cosine similarity
    import torch

    tokenizer, model, device = load_model()

    # e5 models were trained with these labels in front; bge-m3 needs none
    if "e5" in MODEL.lower():
        texts = [("query: " if query else "passage: ") + text for text in texts]

    vectors = []

    for start in range(0, len(texts), BATCH):
        batch = tokenizer(texts[start:start + BATCH], padding=True, truncation=True, max_length=MAX_TOKENS, return_tensors="pt").to(device)

        with torch.no_grad():
            hidden = model(**batch).last_hidden_state

        if "bge" in MODEL.lower():
            pooled = hidden[:, 0]       # bge: the first token's vector stands for the whole text
        else:
            mask = batch["attention_mask"].unsqueeze(-1).to(hidden.dtype)
            pooled = (hidden * mask).sum(1) / mask.sum(1)   # the average over the real tokens

        vectors.append(torch.nn.functional.normalize(pooled.float(), dim=-1).cpu().numpy())

    # stored as float16: half the space on disk
    return np.vstack(vectors).astype(np.float16)

def read_file(db, path):
    if not Path(path).exists():
        with db:
            forget(db, path)
        return "gone"

    try:
        found = passages(read_pages(path))
        vectors = embed([f"{name_key(Path(path).stem)}\n{text}" for _, text in found]) if found else []
        status, error = ("done" if found else "empty"), None
    except Exception as e:
        lines = str(e).strip().splitlines()
        found, vectors, status, error = [], [], "failed", (lines[-1] if lines else type(e).__name__)[:300]

    with db:
        forget_passages(db, path)

        for (where, text), vector in zip(found, vectors):
            row = db.execute("INSERT INTO passages (path, place, text, vector) VALUES (?, ?, ?, ?)", (path, where, text, vector.tobytes()))
            db.execute("INSERT INTO passage_words (rowid, name, text) VALUES (?, ?, ?)", (row.lastrowid, name_key(Path(path).stem), text))

        db.execute("UPDATE files SET status = ?, error = ?, passages = ? WHERE path = ?", (status, error, len(found), path))

    return status if status != "failed" else f"failed ({error})"

def update():
    # one pass over the folders: what is new or changed is read, newest first, so the files
    # you just got are searchable first
    lock = take_lock(LOCK_PATH)

    if lock is None:
        print("Another update is already reading files.")
        return

    found, blocked = scan()

    with closing(connect()) as db:
        with db:
            set_meta(db, "blocked", blocked)

            # vectors from another model mean nothing to this one: every file is read again
            if meta(db, "model") != MODEL:
                db.execute("DELETE FROM passages")
                db.execute("DELETE FROM passage_words")
                db.execute("UPDATE files SET status = 'waiting', passages = 0")
                set_meta(db, "model", MODEL)

            known = {path: (size, mtime) for path, size, mtime in db.execute("SELECT path, size, mtime FROM files")}
            gone = [path for path in known if path not in found]
            new = [path for path in found if path not in known]

            # a file that only moved or was renamed (tidied into Bills) keeps what was read:
            # the same size and the same modified time
            for path in list(new):
                twin = next((old for old in gone if known[old] == found[path] and Path(old).suffix.lower() == Path(path).suffix.lower()), None)

                if twin:
                    db.execute("UPDATE files SET path = ? WHERE path = ?", (path, twin))
                    db.execute("UPDATE passages SET path = ? WHERE path = ?", (path, twin))
                    db.execute("UPDATE passage_words SET name = ? WHERE rowid IN (SELECT id FROM passages WHERE path = ?)", (name_key(Path(path).stem), path))
                    gone.remove(twin)
                    new.remove(path)

            for path in gone:
                forget(db, path)

            changed = [path for path in found if path in known and known[path] != found[path]]

            for path in new + changed:
                db.execute("INSERT OR REPLACE INTO files (path, size, mtime, status, passages) VALUES (?, ?, ?, 'waiting', 0)", (path, *found[path]))

        todo = [row[0] for row in db.execute("SELECT path FROM files WHERE status = 'waiting' ORDER BY mtime DESC")]

        if not todo:
            return

        print(f"{datetime.now():%Y-%m-%d %H:%M:%S} reading {len(todo)} files", flush=True)

        try:
            load_model()
        except Exception as e:
            # no model, no reading: the files stay waiting and are tried again next time
            print(f"could not load the search model {MODEL}: {e}", flush=True)
            return

        results = {}

        for path in todo:
            outcome = read_file(db, path)
            results[outcome.split(" ")[0]] = results.get(outcome.split(" ")[0], 0) + 1

            if outcome.startswith("failed"):
                print(f"  could not read {path}: {outcome[8:-1]}", flush=True)

        print(f"{datetime.now():%Y-%m-%d %H:%M:%S} read {len(todo)} files: " + ", ".join(f"{count} {name}" for name, count in results.items()), flush=True)

# ---- searching ----

def terms(text):
    # words as the full-text search splits them: letters, digits and the vowel signs of Indian
    # alphabets (Python's \w would cut "ભાડા" after each vowel sign)
    found, current = [], ""

    for char in unicodedata.normalize("NFC", str(text).casefold()):
        if char.isalnum() or unicodedata.category(char).startswith("M"):
            current += char
        elif current:
            found.append(current)
            current = ""

    return found + ([current] if current else [])

def word_query(text):
    # "rent agreement amount" -> "rent"* OR "agreement"* OR "amount"*: any of the words, each also
    # as the start of a longer word (bill -> bills, billing)
    kept = [word for word in dict.fromkeys(terms(text)) if word not in STOPWORDS and (len(word) > 1 or word.isdigit())]

    return " OR ".join(f'"{word}"*' for word in kept)

def all_vectors(db):
    # every passage's vector as one matrix, kept in memory until the index changes
    key = db.execute("SELECT count(*), max(id) FROM passages").fetchone()

    if _vectors["key"] != key:
        rows = db.execute("SELECT id, vector FROM passages").fetchall()
        _vectors["ids"] = [row[0] for row in rows]
        _vectors["row_of"] = {pid: n for n, pid in enumerate(_vectors["ids"])}
        _vectors["matrix"] = np.vstack([np.frombuffer(row[1], dtype=np.float16) for row in rows]).astype(np.float32) if rows else None
        _vectors["key"] = key

    return _vectors["ids"], _vectors["row_of"], _vectors["matrix"]

def search(query, types=None, limit=40):
    # passages best first: [{"id", "path", "where", "text", "score"}]; types limits the file types
    with closing(connect()) as db:
        ids, row_of, matrix = all_vectors(db)

        if matrix is None:
            return []

        similarity = matrix @ embed([query], query=True)[0].astype(np.float32)
        words = word_query(query)
        # bm25() is negative, lower is better; the file's name counts three times as much as its text
        matched = db.execute("SELECT rowid, -bm25(passage_words, 3.0, 1.0) FROM passage_words WHERE passage_words MATCH ? ORDER BY bm25(passage_words, 3.0, 1.0) LIMIT ?", (words, POOL)).fetchall() if words else []
        strongest = max((score for _, score in matched), default=0) or 1
        bonus = {pid: WORDS * score / strongest for pid, score in matched if pid in row_of}
        candidates = {ids[n] for n in np.argsort(-similarity)[:POOL]} | set(bonus)
        scores = {pid: float(similarity[row_of[pid]]) + bonus.get(pid, 0.0) for pid in candidates}
        best = sorted(scores, key=scores.get, reverse=True)
        rows = {row[0]: row for row in db.execute(f"SELECT id, path, place, text FROM passages WHERE id IN ({','.join('?' * len(best))})", best)}

    results = []

    for pid in best:
        if pid not in rows or (types and Path(rows[pid][1]).suffix.lower() not in types):
            continue

        _, path, where, text = rows[pid]
        results.append({"id": pid, "path": path, "where": where, "text": text, "score": scores[pid]})

        if len(results) >= limit:
            break

    return results

def counts():
    # ({status: files}, passages, [(path, why) of files that could not be read], [folders refused])
    with closing(connect()) as db:
        by_status = dict(db.execute("SELECT status, count(*) FROM files GROUP BY status").fetchall())
        total = db.execute("SELECT count(*) FROM passages").fetchone()[0]
        failed = db.execute("SELECT path, error FROM files WHERE status = 'failed' ORDER BY mtime DESC LIMIT 3").fetchall()
        blocked = meta(db, "blocked", [])

    return by_status, total, failed, blocked

if __name__ == "__main__":
    # the files service runs this in its own process, so the model's memory is given back after
    if sys.argv[1:] == ["update"]:
        update()
    else:
        print("usage: python -m tools.file_index update")
