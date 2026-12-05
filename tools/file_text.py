import unicodedata
from pathlib import Path

# The words in a file, for searching it and for naming it: [(where, [lines])], where is "page 2",
# "sheet Expenses" or "" for a file without pages. Pictures and scanned PDF pages are read with OCR
# in their own alphabet (tools/ocr.py), so a Gujarati bill photo gives Gujarati text, and so do
# PDF pages whose Gujarati or Hindi letters the PDF stores as garbage.

PICTURES = [".png", ".jpg", ".jpeg", ".heic", ".webp", ".tif", ".tiff", ".bmp"]
TEXTS = [".txt", ".md", ".csv"]
READABLE = [".pdf", ".docx", ".xlsx"] + TEXTS + PICTURES
MAX_PAGES = 300         # pages read from one PDF
OCR_PAGES = 30          # of those, at most this many scanned pages read with OCR (a few seconds each)
MAX_ROWS = 5000         # rows read from one spreadsheet
MAX_CHARS = 2_000_000   # characters read from one text file
SMALL_PICTURE = 200     # pixels: icons and thumbnails have nothing to read
OCR_SIDE = 2400         # a big photo is read at this size: its words stay readable, reading is quicker
SURE = 45               # Tesseract's confidence below which a word in a photo is mostly noise

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

def picture_lines(image):
    from tools.image_word import group_lines
    from tools.ocr import choose_languages, noise, overlap, read_words

    if min(image.size) < SMALL_PICTURE:
        return []

    if max(image.size) > OCR_SIDE:
        image = image.copy()
        image.thumbnail((OCR_SIDE, OCR_SIDE))

    languages, problem = choose_languages(image)

    if problem and problem.startswith("the text does not read"):
        return []   # a photo with nothing to read looks just like this

    if problem:
        raise ValueError(problem)

    words = [word for word in read_words(image, languages, timeout=120) if not noise(word)]
    packs = languages.split("+")

    # Tesseract reads Latin digits in a Hindi or Gujarati line badly with that pack first
    # ("₹12,450" as "42,450", 13% sure) and well with English first (91% sure): a second reading
    # with English first gives the numbers, amounts and dates, wherever it is the surer one
    if packs[0] != "eng" and "eng" in packs:
        english_first = "+".join(["eng"] + [pack for pack in packs if pack != "eng"])

        for number in read_words(image, english_first, timeout=120):
            if not any(char in "0123456789" for char in number["text"]) or noise(number):
                continue

            covered = [word for word in words if overlap(word["box"], number["box"]) > 0.5]

            if all(number["conf"] > word["conf"] for word in covered):
                words = [word for word in words if word not in covered] + [number]

    # lines rebuilt from where the words stand, since the two readings number lines differently
    return [line["text"] for line in group_lines([word for word in words if word["conf"] >= SURE])] if words else []

def pdf_pages(path, max_pages):
    import pymupdf
    from PIL import Image
    from tools.documents import is_scanned
    from tools.edit_file import garbled

    pages = []
    ocr_left = OCR_PAGES

    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            raise ValueError("password protected")

        for page in doc.pages(0, min(doc.page_count, max_pages)):
            text = page.get_text()

            if (is_scanned(page) or garbled(text)) and ocr_left > 0:
                ocr_left -= 1
                pix = page.get_pixmap(dpi=200, alpha=False)
                lines = picture_lines(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
            else:
                lines = text.splitlines()

            pages.append((f"page {page.number + 1}", lines))

    return pages

def sheet_pages(path):
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True, data_only=True)
    pages = []

    try:
        for sheet in book.worksheets:
            lines = []

            for row in sheet.iter_rows(values_only=True):
                cells = [str(cell).strip() for cell in row if cell is not None and str(cell).strip()]

                if cells:
                    lines.append(" | ".join(cells))

                if len(lines) >= MAX_ROWS:
                    break

            pages.append((f"sheet {sheet.title}", lines))
    finally:
        book.close()

    return pages

def read_pages(path, max_pages=MAX_PAGES):
    path = Path(path)
    suffix = path.suffix.lower()

    if suffix == ".pdf":
        pages = pdf_pages(path, max_pages)
    elif suffix == ".docx":
        from tools.documents import docx_text
        pages = [("", docx_text(path).splitlines())]
    elif suffix == ".xlsx":
        pages = sheet_pages(path)
    elif suffix in TEXTS:
        with open(path, encoding="utf-8", errors="replace") as file:
            pages = [("", file.read(MAX_CHARS).splitlines())]
    elif suffix in PICTURES:
        from tools.image_word import load_picture
        pages = [("", picture_lines(load_picture(path)))]
    else:
        raise ValueError(f"cannot read {suffix} files")

    # one way of writing each letter (a PDF may store "ક્ષ" in a different but equal form) and
    # single spaces, so the same words always look the same
    return [(where, [" ".join(unicodedata.normalize("NFC", line).split()) for line in lines if line.strip()]) for where, lines in pages]

def text_of(path, max_pages=3):
    return "\n".join(line for _, lines in read_pages(path, max_pages) for line in lines)
