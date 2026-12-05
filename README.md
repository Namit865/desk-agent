# Desk Agent

Cross-platform GenAI desk agent (macOS + Windows + Linux where noted): you speak or type in normal language → an LLM understands the request → it calls tools (normal Python functions) on your PC → runs a small loop until that request is done → short confirmation. It can also answer normal chat when no tool is needed.

Not a chatbot that only answers. Not training an LLM from scratch. The engine is general (LLM + tools). v1 tools are limited on purpose.

## Status

v1 core is working:

- Tools: `save_note`, `read_notes`, `set_reminder`, `list_reminders`, `open_file`, `deep_research`, `pdf_to_word`, `summarize_document`, `convert_file`, `edit_file`, `send_whatsapp`, `save_contact`, `link_whatsapp`, `ask_files`, `find_files`, `index_files`, `tidy_downloads`, `undo_tidy`
- Agent loop: LLM plans JSON → registry runs tools → repeats until `done` (research returns after one call); a sentence with several steps that hand a file along becomes one `chain`
- Brain: **Groq first** → **Ollama** (`qwen2.5:14b`) if Groq fails; Gemini helpers remain in code but are not in the default `ask()` chain
- CLI: `python main.py` — type a request, or `exit` to quit
- Chat: if no tool is needed, router returns `done` with a normal helpful answer (not tools-only)
- Voice: type `listen` for mic mode (Groq Whisper, English-locked → same `run` loop); say `text` to return to keyboard; Piper TTS (loaded once) speaks every reply and Enter skips it mid-sentence; silence times out instead of crashing
- Research in rounds, like a person: the model splits the question into sub-questions and searches → pages from different sites are read at the same time (article text only via `trafilatura`, PDFs too; video and login sites skipped) → a long page is cut to the parts about the question with BM25, the classic search-engine score → the model takes notes, each tagged with its source → it checks which sub-questions are answered and searches for what is missing (up to 3 rounds) → the answer cites a source after every claim (`[2]`), and a citation of a page never read is removed. Page text is passed as material, not instructions, so a page saying "ignore previous instructions" cannot steer it. With no readable page it says so instead of answering from nothing. Each answer is saved as a report with its sources and every note in `data/research/`
- Reminders: saved in a small SQLite database (`data/reminders.db`); one **background service** (`tools/reminder_service.py`) checks it every 5 seconds and shows what is due. The service starts at login (macOS launchd agent, Windows Run entry, Linux autostart), so reminders **survive restarts**; one that fell due while the computer was off shows as `Missed at 18:00 on 30 Sep: …`. One copy runs at a time (OS file lock); `data/reminders.log` records what was shown. An old `data/reminders.txt` is imported once and kept as `reminders.txt.imported`
- Open by name: say `open downloads` or `open desk-agent` — no paths. Resolves in layers: known places (`Downloads`, `Desktop`, …) → literal path → search. Search uses Spotlight on macOS and a depth-capped walk of the home folder elsewhere (also the macOS fallback when Spotlight finds nothing). Results are ranked by exact name, then shallowest, then most recent; two folders with the same name means it lists them and asks instead of guessing
- Loop hardening: bad JSON / incomplete replies / tool errors return a message instead of crashing `main.py`; a tool call missing a parameter (e.g. `when`) is refused before it runs
- PDF → Word: finds the PDF by name, OCRs scanned PDFs (`ocrmypdf` + Tesseract), then **measures** the result: words in the PDF vs words in the Word file → `99.5% text match, 4 of 555 words changed`. Never overwrites an existing `.docx`. Two layouts, picked from the page (or say which):
  - **Flowing text** (letters, reports, papers): editable text that reflows. `pdf2docx`, or **Microsoft Word itself on Windows** when Word is installed (falls back to `pdf2docx` if Word fails or keeps less text). Shadows are removed first: Word has no soft masks, so they turned into black boxes and doubled words
  - **Exact layout** (designed pages: resumes, flyers, letterheads, text on coloured panels): a picture of the page design (shadows, photos, icons as they look) behind editable text boxes placed where each line was, so nothing drifts away from its text. Letter spacing keeps every line exactly as wide as in the PDF even when a stand-in font is used, so centred lines and their shadows still line up
  - **Letters the PDF does not name**: some PDFs draw "Th" or "fi" as one joined glyph without saying which letters it stands for, so Pages showed `?e Deputy Engineer`. OCR (Tesseract) reads the whole word, the known letters give away the missing ones, and the PDF copy being converted gets the missing entry
  - **Fonts**: fonts not installed on this computer (including Office's Calibri / Cambria from the Word template) are swapped for an installed font of the same kind, so Pages stops reporting missing fonts
- Summaries: PDF / Word / text files; long files are split into parts, each part summarized, then one summary from the parts (map → reduce)
- Recall: ask "what are my notes?" or "any reminders today?" and the router answers from the saved files
- Change words in a picture or PDF and get the finished file back, no Word in between: *in the volleyball image change the date to 20 October and give me a pdf*. The file is read (OCR for pictures and scans, the PDF's own text otherwise), the request becomes exact edits (`line 3: "15 ઓક્ટોબર" → "20 ઓક્ટોબર"`) and every edit is checked against the real text, so the model cannot invent what to change; a quoted request (*change "15" to "20"*) needs no model at all. In a picture only the changed words are redrawn, in the line's size, colour, weight (regular or bold, measured against the font) and drop shadow, on its old baseline; words that must slide (a longer or shorter word, a centred line) move as their own pixels, so their shapes stay exact, and every other line stays the same pixel for pixel. In a PDF with real text the words are changed as text, in the PDF's own font when it has the letters, keeping centred, left or right alignment (an amounts column stays lined up); a Gujarati or Hindi line in a PDF is read by OCR and only that line is redrawn as a picture, since PDFs do not keep those joined letters reliably. Each changed line is read back to check it, and a new file is saved (`volleyball (edited).pdf`); the original is never touched. Text only: colours, photos and shapes need an image-generating model
- Picture to Word, in any alphabet: *convert the volleyball image to word* keeps the picture as the page and makes its words editable where they stand. The alphabet is found from the letters themselves (a quick read with every installed language pack, then the Unicode block most letters fall in), because Gujarati read with the English pack comes out as Latin look-alikes (`વોલીબોલ` → `dicletia`) and Tesseract's own script guess called a Gujarati poster "Latin". The picture is read several ways (layout-aware, sparse, smoothed, each colour channel) since no single way reads every poster; where readings disagree the spot is read again on its own. The old letters are painted out of the picture (OpenCV inpainting) so an edited word does not show the old one underneath; each line becomes a text box on its old baseline, sized from the line's width and its words' heights, in its colour, bold when its strokes are thick, in a font that really has its letters (Gujarati Sangam MN on a Mac, Nirmala UI on Windows). Words the OCR was unsure of are listed. Scanned PDFs read in their own alphabet too, and *exact* layout keeps their words in place
- File conversion, any format to any other it can reach: each converter is one step (png → jpg, jpg → pdf, pdf → docx, mp4 → mp3 …) and a breadth-first search chains steps, so `heic → docx` runs `heic → pdf → docx` with OCR. A failing converter is set aside and the next shortest chain is tried. Missing programs are named (`needs ffmpeg (brew install ffmpeg)`)
- WhatsApp, from your own number: *"send the pdf abc to rahul on whatsapp"*. The file is found by name like every other tool, the person by name from three places: contacts you saved (`save contact rahul +91 98765 43210`), your phone's contacts that WhatsApp syncs to desk-agent once it is linked, and the Mac's Contacts app. Two modes:
  - **Ready to send** (default): opens the chat in the WhatsApp app with the file attached, and stops. You check it and press Enter, so nothing goes out that you did not see. Uses the official app only
  - **Direct** (say *"send it directly"*): desk-agent is a linked device on your WhatsApp, like WhatsApp Web, and sends by itself. The reply comes only from WhatsApp's server confirming it (`WhatsApp's server confirmed it at 14:03:09`); a timeout says the file *may or may not* have arrived instead of guessing. Stricter on purpose: the file name must match exactly and `abc.pdf` next to `abc.docx` makes it ask which one. Runs in its own process (`tools/whatsapp_link.py`), so a crash in the WhatsApp library cannot take the agent down
- WhatsApp to yourself and in everyday words: *me, myself, my number, mujhe, khud ko* all mean you. Your number comes from a contact saved as `me`, your linked WhatsApp, or the Mac's My Card in Contacts; if none has it, it asks once ("What is your own WhatsApp number?"), saves the answer and finishes the send. No file name needed for the newest file: *send my latest download to me*, *latest pdf*, *newest screenshot* (or *ss*), *newest photo on desktop*. Words around names are ignored: *abc wali pdf harsh ko*, *the file named abc*, *rahul on whatsapp*. A file that is not found gets a plain answer with what to say instead
- WhatsApp remembers who you mean. A name that fits two people gets a numbered question, and the answer alone finishes the send: `1`, `the first one`, `dusra`, `harsh patel`, a number, or `cancel` (for 5 minutes; anything else is a new request). Each send is remembered as *words said → number* in `data/contact_history.json`; once you pick the same person twice for the same words (`harsh bhai` and `harsh` count as the same words), it stops asking and says `I picked Harsh Patel because you chose them for 'harsh bhai' before`, with the numbers to switch. A different pick makes it ask again until the new habit is picked twice. Words like *bhai, ben, didi, ji, sir, uncle* are ignored when nobody is saved with them, but words for relatives (*bhabhi, mama*) are not, because they name someone else. When one person has a landline and a mobile, the landline is dropped: WhatsApp needs a mobile number
- One sentence, many steps: *take my latest screenshot, change 2026 to 2027, make it a PDF and send it to Harsh bhai*. The router writes the steps in order, and `@1` in a step means the file step 1 made or found, so each step works on the file the step before really saved (newest screenshot → `edit_file` saves `Screenshot … (edited).pdf` → `send_whatsapp` attaches exactly that file), never on a guess from a name. The plan is shown first; a plan that sends anything waits for *yes* (or *no*) before its first step runs. If a step fails or gives no file, the steps after it do not run and the reply says which and why. Every tool that makes or finds a file remembers it, so *send it to mom* right after a conversion or an answer from your files sends that file. *latest screenshot*, *latest download* and *newest pdf* now work in every tool, not only WhatsApp
- Ask your computer anything: *what was the amount in my rent agreement?* reads like a person who has read your files: `Rs. 18,000/- … [1] scan_0042.pdf, page 1: "The monthly licence fee (rent) shall be Rs. 18,000/- …"`. The answer quotes the exact line, and the quote is checked against the file's own text, so the model cannot put words in a file's mouth; no line, no answer. *find the photo of the electricity bill from March* returns that photo (not January's PDF, not February's photo), and *send it to mom* sends it. How it works:
  - **Reading:** a background service reads every PDF, Word file, spreadsheet, text file and picture in Downloads, Documents and Desktop (folders you can change). Pictures and scanned pages go through OCR in their own alphabet; Latin digits inside Gujarati or Hindi lines are read a second time with English first, because Tesseract reads `₹12,450` as `42,450` (13% sure) with the Hindi pack first and right (91%) with English first. New files are read first; a moved or renamed file keeps what was read; a deleted one is forgotten; iCloud files not on the Mac are skipped, so nothing is downloaded
  - **Meaning:** each passage of a few lines gets an embedding from **bge-m3**, a multilingual model that runs on this computer (on the Mac's GPU through Metal): 1024 numbers, close together for passages that mean the same thing in any language. Picked by testing: on 14 questions in English, Gujarati and Hindi about mixed-language files, bge-m3 put the right file first 14 times, multilingual-e5-base and Qwen3-Embedding-0.6B 13, multilingual-e5-small 11
  - **Words:** SQLite full-text search (FTS5, BM25 ranking) with Gujarati and Hindi vowel signs kept inside words, for exact things: a PNR, a service number, a name
  - **Together:** a passage's score is its meaning score plus a bonus of at most 0.1 for shared words. Rank fusion (the usual way) hid the Hindi insurance notice behind English bills that share the words "due date", because full-text search cannot see Hindi words at all; scoring keeps the strong cross-language match on top
  - **Answer:** the best 8 passages (at most 3 from one file) go to the language model with their file names and dates. The search itself never leaves the computer; only those passages do
- Tidy Downloads: *keep my Downloads organised*. Each new download is read and named from what is in it, then filed into a folder inside Downloads: `scan_0042.pdf → Bills/2026-10 Electricity bill - Torrent Power.pdf`. Folders: Bills, Receipts, Tickets, Bank, Tax, Insurance, Medical, School, Work, ID cards, Home, Personal, Screenshots, Photos, Documents; installers, archives, music and videos by type, without reading. The name is checked against the text: a month whose year the file does not mention, or a company it does not name, is left out of the name rather than guessed. It waits until a download has sat unchanged for a minute (browsers write in parts), never deletes or overwrites, and leaves files desk-agent made itself where they are. Every move is written down: *undo the last tidy*, *put scan_0042 back*, *undo all tidying today*; a file you put back is never moved again. *tidy my downloads now* files what is already there; *what did tidy do?* lists the latest moves
- Files by name, by path or by "that file": `november_rni`, `downloads/windows data/backpass/Rni/november_rni`, a path pasted from Finder or the terminal (`/Users/you/Downloads/windows\ data/…`, quoted or with `~`) all work, with or without the extension. A wrong folder or name says which part is wrong and what is there instead (`There is no file called 'novembr_rni' in …/Rni. There is: november_rni.numbers.`). *it*, *that file*, *the same file* mean the last file a tool made, found or worked on, even one whose conversion failed. When there is none, *Which file do you mean?* takes the answer alone (`november_rni`, or a path) and the plan carries on; a whole new sentence is a new request, *cancel* drops it
- Numbers → Excel without the Numbers app: `numbers-parser` reads the .numbers file itself; every sheet and table, merged cells, fonts, colours, borders, column widths, dates, percentages and text like phone numbers (leading zeros kept) are copied, then the saved .xlsx is read back and every filled cell compared with the Numbers file (`all 28 filled cells checked against the Numbers file: identical`). Formulas arrive as their results. The Numbers app, when installed anywhere (found by its App Store id, not one fixed folder), is used for the other iWork conversions
- Next: daily use, then a router test set, fuller conversation memory (today only *it* = the last file), or a non-CLI front door



## What it does (v1)

- Save notes → `data/notes.txt`
- Set reminders → `data/reminders.db` + native OS notification (fires after you quit `main.py`, and after a restart)
- Open a folder by name, not by path (Spotlight on macOS, home-folder walk on Windows/Linux)
- Deep research a topic → a cited answer in the terminal, a report in `data/research/`, history under `data/history/`
- Convert a PDF to an editable Word file next to it (`report.pdf` → `report.docx`)
- Summarize a PDF, Word, text or markdown file → answer in the terminal + `data/summaries/`
- Read back notes and upcoming reminders
- Convert files between 40 formats: pictures (png, jpg, webp, heic, gif, bmp, tiff, ico), pdf, documents (docx, doc, odt, rtf, md, txt, html, pages, epub), data (csv, xlsx, json, xls, ods, numbers), slides (pptx, ppt, odp, key), audio (mp3, wav, m4a, aac, flac, ogg, opus) and video (mp4, mov, mkv, webm, avi)
- Send a file or a message to someone on WhatsApp, from your own number (ready to send, or directly)
- Run several steps from one sentence, each on the file the step before made (shown first; anything that sends waits for a yes)
- Answer questions from what is inside your own files, quoting the exact line; find a file by what is in it
- Name new downloads from their contents and file them into folders; undo any move with a sentence
- Normal questions / chat → answered in the terminal without forcing a tool

Example: *"save a note that I need to call mom and remind me at 6pm"* → note tool + reminder tool → short confirmation.

Example: *"research a PyTorch learning roadmap from math basics"* → `deep_research` → `Short answer: start with linear algebra [1], then calculus and the chain rule [2][3]…`, the sources it cites, and `Full report with all notes: data/research/2026-10-03-1412-research-a-pytorch-learning-roadmap.md`.

Example: *"convert my resume pdf to word"* → `pdf_to_word` → `Converted resume.pdf to ~/Downloads/resume.docx (exact layout, 2 pages, 100.0% text match, 0 of 612 words changed)`.

Example: *"convert report.pdf to word, I want to edit it"* → `pdf_to_word` with `layout: flow` → reflowing text.

Example: *"summarize the quarterly report"* → `summarize_document` → summary in the terminal.

Example: *"convert logo to jpg"* → `convert_file` → `Converted logo.png to ~/Pictures/logo.jpg (png -> jpg). Note: transparent parts filled with white, JPG has no transparency`.

Example: *"in the volleyball image change the date to 20 october and give me a pdf"* → `edit_file` → `Changed volleyball.png and saved ~/Downloads/volleyball (edited).pdf: '15 ઓક્ટોબર' -> '20 ઓક્ટોબર': the line is now 'તારીખ: 20 ઓક્ટોબર, સવારે 9 વાગ્યે' (checked by reading it back). Everything else is unchanged.`

Example: *"convert the volleyball image to word"* → `convert_file` → `Converted volleyball.png to ~/Downloads/volleyball.docx (png -> docx). Note: text placed where it stands, 1 page, 6 lines read as Gujarati + English`.

Example: *"send the pdf named abc to rahul on whatsapp"* → `send_whatsapp` → `Opened your WhatsApp chat with Rahul Sharma (+91 98765 43210) and attached abc.pdf. Check it, then press Enter to send.`

Example: *"send abc pdf to rahul directly"* → `send_whatsapp` with `direct` → `Sent abc.pdf to Rahul Sharma (+91 98765 43210) on WhatsApp. WhatsApp's server confirmed it at 14:03:09.`

Example: *"take my latest screenshot, change 2026 to 2027, make it a pdf and send it to harsh bhai"* → `chain` → `Plan: 1. Change latest screenshot: change 2026 to 2027, saved as pdf 2. Send the file from step 1 to harsh bhai on WhatsApp (the chat opens with it ready, you press Enter). Say yes to start, or no.` → *yes* → both steps, each with its own result.

Example: *"insurance premium kitna hai aur kab tak bharna hai?"* → `ask_files` → `प्रीमियम ₹12,450 है और इसे 15 नवंबर 2026 तक भरना है। [1]` with `[1] doc_scan.pdf, page 1: "प्रीमियम ₹12,450 दिनांक 15 नवंबर 2026 तक देय है"` (a scanned Hindi letter).

Example: *"find the photo of the electricity bill from march and send it to mom"* → `chain` of `find_files` and `send_whatsapp`.

Example: *"keep my downloads organised"* → `tidy_downloads` → on; *"undo the last tidy"* → `undo_tidy` → `Put 2026-10 Electricity bill - Torrent Power.pdf back in ~/Downloads as scan_0042.pdf.`

Example: *"what is quantization?"* → chat-style `done` answer (no tool).

## How to run

```text
pip install -r requirements.txt
```

Windows-only packages (`win11toast`, `pywin32`) are marked in `requirements.txt`, so pip skips them on macOS and Linux. Reminder notifications on Mac use built-in `osascript` (no extra package).

**File conversion extras (optional):** audio and video need ffmpeg (`brew install ffmpeg` / `winget install ffmpeg`); `.pages`, `.numbers` and `.key` files, and Office files to PDF on a Mac, use Pages / Numbers / Keynote (macOS asks once whether the terminal may control them); LibreOffice (libreoffice.org) adds doc, odt, rtf, xls, ods, ppt, odp on any system; Microsoft Word is used on Windows. Without them the rest still works, and docx → pdf falls back to docx → md → html → pdf (text, headings, lists and tables; no pictures).

**Microsoft Word on Windows:** flowing PDF → Word conversions use Word's own PDF reader when Word 2016 or newer is installed. The agent opens a separate hidden Word, and sets Word's per-user `DisableConvertPdfWarning` option so Word's "Word will now convert your PDF" question cannot stall it. Word for Mac has no PDF converter and Pages cannot open PDFs, so macOS uses `pdf2docx` / exact layout; the `.docx` opens in Word or Pages.

**Scanned PDFs and pictures (OCR)** need the Tesseract program as well as the `ocrmypdf` package: `brew install tesseract` on macOS, the [UB Mannheim installer](https://github.com/UB-Mannheim/tesseract/wiki) on Windows, `apt install tesseract-ocr` on Linux. Without it, typed PDFs still convert; scanned pages stay as images and the reply says why.

**Gujarati, Hindi and other alphabets:** Tesseract reads only the alphabets whose language packs are installed. On a Mac run `brew install tesseract-lang` once (every language); on Windows run the Tesseract installer again and tick the languages under *Additional language data*. The agent then finds the alphabet by itself; to force one, set `OCR_LANGUAGE=guj+eng` in `.env`. Until the packs are there, every picture or scan reply says so instead of writing Latin look-alikes into Word.

**Your files (ask_files, find_files, tidying Downloads)**

- The first question about your files starts the **files service** (`tools/files_service.py`, at login too, like the reminders service) and downloads the search model `BAAI/bge-m3` once (about 2 GB, into the Hugging Face cache). Reading a few hundred files takes minutes; pictures and scans are the slow part (OCR). Say *file index status* to see how far it is, *also read my Pictures folder* or *stop reading Desktop* to change the folders, *stop reading my files* to stop. Set `EMBED_MODEL` in `.env` to use another model (for a smaller one: `intfloat/multilingual-e5-base`); every file is then read again
- On a Mac, the service may need permission to read Downloads, Documents and Desktop when it starts at login: allow Python in System Settings → Privacy & Security → Files and Folders (or Full Disk Access). *file index status* says when a folder was refused
- What leaves the computer: only the few passages that match a question (to answer it), and the start of a new download's text (to name it), sent to the language model (Groq, or Ollama locally). The index, the search and the model run here; `data/file_index.db` and `data/tidy.db` are git-ignored
- `data/files_service.log` says what the service read, filed and could not read

**WhatsApp**

- *Ready to send* needs only the WhatsApp app, signed in (Mac App Store / Microsoft Store). On a Mac, to let desk-agent attach the file for you, allow the app you run it in (Terminal, iTerm or VS Code) once in System Settings → Privacy & Security → Accessibility; without that it opens the chat, copies the file, and you press ⌘V. macOS also asks once whether it may control System Events and Contacts. On Linux, which has no WhatsApp app, it opens WhatsApp Web and you attach the file.
- *Direct* needs, on a Mac, `brew install libmagic` (the `neonize` package reads file types with it). Then say **link whatsapp**: a code appears in the terminal (also saved as `data/whatsapp_qr.png`); scan it with WhatsApp → Settings → Linked devices → Link a device. Your phone then lists "Desk Agent" there, and desk-agent copies your contact names (`Linked to WhatsApp as +91…, with 312 contact names`). To stop, remove "Desk Agent" on the phone, or run `python tools/whatsapp_link.py unlink`.
- Know what direct means: WhatsApp offers no official way for a program to send from a personal number, so this uses an unofficial library (`neonize`, built on `whatsmeow`) that talks to WhatsApp the way WhatsApp Web does. It is against WhatsApp's terms; WhatsApp can break it with an update (`pip install -U neonize` usually fixes it) and, rarely, restrict an account that automates. Sending your own files to your own contacts now and then is the lowest-risk use; never use it for bulk messages. WhatsApp also drops a linked device the phone has not seen for 14 days: say **link whatsapp** again.
- `data/whatsapp.db` is the link itself: whoever has that file can send messages as you. It is git-ignored and stays on this computer; keep it that way.
- Phone numbers saved without a country code use your computer's region (System Settings → General → Language & Region). Set `WHATSAPP_REGION=IN` (or your country code) in `.env` to choose it yourself.

**LLM setup**

- **Groq (preferred):** set `GROQ_API_KEY` in `.env` (see `.env.example`). Never commit `.env`.
- **Local fallback:** install [Ollama](https://ollama.com), pull `qwen2.5:14b`, leave Ollama running.
- **Gemini (optional / unused in default ask):** set `GEMINI_API_KEY` only if you wire it back into `ask()` later.

```text
python main.py
```

Type a normal-language request. Type `listen` for voice mode, say `text` to switch back. Type `exit` to quit. Agent replies are printed and spoken (Piper).

## Project layout

```
desk-agent/
  main.py          # type requests here
  agent/
    llm.py         # ask(): Groq → Ollama (Gemini code present, not default)
    loop.py        # decide → tools → history → done
    chain.py       # one sentence, many steps: plan, wait for yes before sending, hand each file to the next step
  tools/
    registry.py    # tool menu + lookup
    notes.py
    reminder.py    # reminders database, start-at-login entry (Mac / Windows / Linux)
    reminder_service.py # background service: shows reminders when due, catches up after a restart
    background.py  # background services: one copy at a time (file lock), start at login, OS notifications
    files_service.py # background service: tidies Downloads, keeps the file index up to date
    file_text.py   # the text of a PDF, Word file, spreadsheet, text file or picture (OCR in its own alphabet)
    file_index.py  # passages + bge-m3 embeddings + FTS5 in SQLite; search by meaning and words together
    ask_files.py   # ask_files (answers with checked quotes), find_files, index_files
    tidy.py        # tidy_downloads: name from contents, file by kind, every move written down; undo_tidy
    outputs.py     # files the tools made or found: what "@1" in a chain and "it" mean
    files.py       # open_file + resolve_file: name → known places / path / Spotlight search
    documents.py   # pdf_to_word (OCR, layout choice, Word on Windows, text match) and summarize_document
    pdf_clean.py   # PDF copy without shadows / see-through duplicate text, unnamed glyphs named via OCR
    fonts.py       # font names, installed-font lookup and swaps, width measuring
    convert.py     # convert_file: finds the file, searches the shortest converter chain, runs it
    converters.py  # every direct conversion (Pillow, PyMuPDF, python-docx, openpyxl, ffmpeg, office apps)
    exact_layout.py # exact layout .docx: page design picture + positioned text boxes
    ocr.py         # Tesseract: finds the alphabet, reads a picture several ways, settles disagreements
    image_word.py  # picture -> Word: erases the old letters, puts each line back where it stood
    edit_file.py   # edit_file: request -> checked edits -> picture or PDF changed -> read back -> new file
    image_edit.py  # changes words in a picture: redraws the changed words, slides the rest as their own pixels
    pdf_edit.py    # changes words in a PDF's text, in its own font, keeping the line's alignment
    contacts.py    # who "rahul" is: saved contacts, WhatsApp's synced contacts, the Mac Contacts app
    whatsapp.py    # send_whatsapp: ready to send (WhatsApp app, you press Enter) or direct; link_whatsapp
    whatsapp_link.py # direct mode's own process: linked device (neonize), link / send / unlink
    research.py    # deep_research pipeline
    voice.py       # listen_once (Groq Whisper) + speak (Piper TTS)
  assets/
    voices/        # Piper .onnx voice files (local; usually gitignored)
  data/
    notes.txt, reminders.db, reminders.log   # personal, kept out of git
    file_index.db, tidy.db, files_service.log, made_files.txt   # file index, tidy moves (for undo), files desk-agent made; kept out of git
    contacts.json, contact_history.json, whatsapp.db   # saved numbers, who each name meant, the WhatsApp link; kept out of git
    research/      # one report per research: answer, sources, what is still unknown, all notes (runtime)
    summaries/     # last summary per file (runtime)
    history/       # saved research answers (runtime)
```



## Tools (v1)


| Tool          | Status | What it does                                                            |
| ------------- | ------ | ----------------------------------------------------------------------- |
| save note     | done   | append text to `data/notes.txt`                                         |
| reminder      | done   | saved in SQLite; background service shows it, survives restarts         |
| open file     | done   | open a folder by name; asks when the name is ambiguous                  |
| deep research | done   | plan → search → read → notes with sources → what is missing? → cited answer |
| read notes    | done   | read back `data/notes.txt`, router answers from it                      |
| list reminders| done   | reminders not yet shown, sorted; overdue ones marked                     |
| pdf to word   | done   | find PDF → OCR if scanned → remove shadows → flowing or exact layout → text match |
| summarize     | done   | find file → split into parts → notes per part → one summary             |
| edit file     | done   | read file → request becomes checked edits → only those words change → read back → new PDF or picture |
| convert file  | done   | find file → shortest converter chain (breadth-first search) → run it    |
| send whatsapp | done   | find file + person → WhatsApp app with the file attached, or send directly as a linked device |
| save contact  | done   | name → phone number (any country's format) in `data/contacts.json`      |
| link whatsapp | done   | code to scan → desk-agent becomes a linked device → contact names synced |
| chain         | done   | several tools in order, each on the file the step before made; plan shown, yes before sending |
| ask files     | done   | search your files by meaning + words → model answers → quote checked against the file |
| find files    | done   | search → model picks the file that fits the description → remembered for "send it" |
| index files   | done   | status, update, on / off, add or remove a folder                        |
| tidy downloads| done   | read new download → name from contents → file into a folder → notify   |
| undo tidy     | done   | put back the last, a named, today's or every filed file                 |




## Stack

- Python
- LLM: Groq (primary) + Ollama local fallback (`qwen2.5:14b`)
- Web search: `ddgs`; page text: `trafilatura`
- Conversion: Pillow + `pillow-heif` (pictures), `openpyxl` (Excel), `numbers-parser` (Numbers files, Python 3.11+), `markdown`, ffmpeg (audio / video), office apps when present
- Documents: `pdf2docx` + PyMuPDF (PDF → Word), `pikepdf` (shadow cleanup), `ocrmypdf` + Tesseract (OCR), `python-docx` (Word files), Microsoft Word via `pywin32` on Windows
- WhatsApp: the official app (ready to send); `neonize` linked device (direct); `phonenumbers` for numbers
- File search: `transformers` + PyTorch running `BAAI/bge-m3` embeddings on this computer (Metal on a Mac), SQLite FTS5 for words, NumPy for the similarity
- Tools: normal Python functions via a registry
- OS: macOS + Windows + Linux (notify / open path branched by platform)

