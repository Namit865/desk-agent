from tools.registry import call_tool, get_tool
from tools.whatsapp import answer_pending
from tools.outputs import last_file
from agent.chain import FILE_QUESTION, answer_file, answer_plan, start_chain, wait_for_file, with_last_file
from agent.llm import ask
import json
import re
from datetime import datetime

def decide(user_text,already):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    last = last_file()

    res = ask("""
        You are a JSON tool router. Output ONE JSON object only. No markdown. No extra words.

        Tools and exact shapes:
        {"name":"save_note","text":"note content"}
        {"name":"read_notes","text":""}
        {"name":"set_reminder","text":"what to remind","when":"YYYY-MM-DD HH:MM:SS"}
        {"name":"list_reminders","text":""}
        {"name":"open_file","text":"folder name to open"}
        {"name":"pdf_to_word","text":"pdf file name to convert","layout":"auto"}
        {"name":"summarize_document","text":"file name to summarize (pdf, docx, txt, md)"}
        {"name":"convert_file","text":"file name to convert","to":"format to make, like jpg, png, pdf, docx, txt, xlsx, mp3"}
        {"name":"send_whatsapp","text":"file name to send, or empty for a message only","to":"person name or phone number","message":"words to send, or empty","direct":false}
        {"name":"save_contact","text":"person name","number":"phone number"}
        {"name":"link_whatsapp","text":""}
        {"name":"edit_file","text":"picture or pdf file name","instruction":"the change in the user's words","to":"pdf, png, jpg, or empty for the same type"}
        {"name":"ask_files","text":"the user's question about what is inside their own files"}
        {"name":"find_files","text":"what the file is or what is in it"}
        {"name":"index_files","text":"status, update, on, off, add <folder> or remove <folder>"}
        {"name":"tidy_downloads","text":"on, off, now or status"}
        {"name":"undo_tidy","text":"which file to put back (its old or new name), last, or all"}
        {"name":"deep_research","text":"research question"}
        {"name":"chain","steps":[tool calls in the shapes above, in the order they run]}
        {"name":"done","text":"short confirmation"}
        {"name":"unknown","text":"why you cannot help"}

        Rules:
        1. Choose exactly one tool per reply (a chain is one reply).
        2. Use Current local time to turn relative times ("in 30 seconds", "in 2 minutes", "at 6pm") into absolute when. For set_reminder, when is required. Never put "in 30 seconds" only in text.
        3. If Already used tools shows the needed tool is finished, reply done and confirm what was just done for the first time ("Reminder set for 6pm", "Opened desk-agent"). Never say "already". Do not call the same tool again for the same request.
        4. Two user asks that do not share a file → do the next unfinished one only.
        5. deep_research at most once. If it is already in Already used tools, reply done.
        6. If you cannot follow these shapes, reply unknown.
        7. use tools only when the user wants a side effect (save, remind, open, research, convert, edit, summarize, send on WhatsApp, tidy) or asks about their saved notes, reminders or own files
        8. If they are chatting or asking for an explaination, use done and write a clear helpful answer in text.
        9. Stay short unless they ask for details.
        10. For open_file, pdf_to_word, summarize_document and convert_file, text is the plain name the user said ("downloads", "desk-agent", "resume", "report.pdf"). Never invent an absolute path.
        11. If a tool result is a failure or a question, reply done and pass that message to the user. Do not call the tool again.
        12. After read_notes or list_reminders, reply done and answer the user's question from that result (all of them, or only the ones they asked about).
        13. After pdf_to_word, reply done with where the Word file was saved, the layout, the text match, and any note from the result.
        14. For pdf_to_word, layout is "exact" when they want it to look exactly like the PDF (keep the design), "flow" when they want normal reflowing text to edit, else "auto".
        15. To turn any other file into another format use convert_file (png to jpg, jpg to pdf, docx to pdf, heic to jpg, xlsx to csv, mp4 to mp3). A picture to Word ("the volleyball image to word") is convert_file with to "docx": the picture stays and its words become editable where they stand. A PDF to Word goes to pdf_to_word.
        16. After convert_file, reply done with where the new file was saved and any note from the result.
        17. For send_whatsapp, text is only the file name or what describes the file, never the person or "whatsapp"; to is the person as the user said it, and "me" when they send it to themselves (me, myself, my number, mujhe, khud ko); message is only words the user wants sent to them. Examples: "send the pdf named abc to rahul" -> text "abc pdf", to "rahul". "abc wali pdf harsh ko whatsapp kar do" -> text "abc pdf", to "harsh". "send my latest download to myself" -> text "latest download", to "me". "send the newest screenshot to mom" -> text "newest screenshot", to "mom".
        18. direct is true only when the user says to send it directly, automatically or without opening WhatsApp. Otherwise direct is false.
        19. "save rahul's number +91 98765 43210" -> save_contact. "my number is +91 98765 43210" -> save_contact with text "me". "link my whatsapp" -> link_whatsapp.
        20. To change words inside a picture or PDF and get the finished file back (not a Word file), use edit_file. text is only the file name, instruction is what to change in the user's own words (keep their quotes), to is pdf, png or jpg only if they ask for that type. Example: "in the volleyball image change the date to 20 october and give me a pdf" -> text "volleyball image", instruction "change the date to 20 october", to "pdf".
        21. A question about what is inside the user's own files or papers (an amount, a date, a name in their bill, agreement, ticket, payslip or screenshot) is ask_files with the question as text: "what was the amount in my rent agreement?" -> ask_files. General knowledge is not ask_files.
        22. To find a file by what it is or what is in it, use find_files with that description: "find the photo of the electricity bill from march" -> find_files, text "photo of the electricity bill from march".
        23. "keep my downloads organised", "stop tidying my downloads", "tidy my downloads now", "is tidying on?" -> tidy_downloads with on, off, now or status. "undo the last tidy", "put scan_0042 back", "undo all tidying" -> undo_tidy.
        24. "index my files", "how many files have you read?", "also read my Pictures folder", "stop reading my files" -> index_files.
        25. When the request needs two or more tools and a later one works on the file an earlier one makes or finds, reply chain with every step. In a step, text "@1" is the file step 1 made or found, "@2" the file of step 2. Start with find_files only when the user describes the file by what is in it or what it is about ("the electricity bill from march"); a file name, "latest download" or "newest screenshot" goes straight into the tool that uses it. Examples:
            "take my latest screenshot, change 2026 to 2027, make it a pdf and send it to harsh bhai" -> {"name":"chain","steps":[{"name":"edit_file","text":"latest screenshot","instruction":"change 2026 to 2027","to":"pdf"},{"name":"send_whatsapp","text":"@1","to":"harsh bhai","message":"","direct":false}]}
            "find the photo of the electricity bill from march and send it to mom" -> {"name":"chain","steps":[{"name":"find_files","text":"photo of the electricity bill from march"},{"name":"send_whatsapp","text":"@1","to":"mom","message":"","direct":false}]}
            "convert report.docx to pdf and summarize it" -> {"name":"chain","steps":[{"name":"convert_file","text":"report.docx","to":"pdf"},{"name":"summarize_document","text":"@1"}]}
        26. "it", "that", "this file" or "the same file" with no file named means Last file made or found (below): write text as "@last", never its name or path. "send it to mom" -> {"name":"send_whatsapp","text":"@last","to":"mom","message":"","direct":false}

    User asked this question:
    """ + user_text + f"\n\nCurrent local time is: {now_str}\n" + (f"Last file made or found: {last}\n" if last else "") + "Already used tools: " + (already if already else "none"))

    return parse(res)

def parse(res):
    # models sometimes wrap the JSON in ``` fences or add a word around it: take the outermost {...}
    for text in (res, (re.search(r"\{.*\}", res or "", re.S) or [""])[0]):
        try:
            return json.loads(text)
        except (json.JSONDecodeError, TypeError):
            continue

    print(f"Bad Json from model: {res}")

    return {"name":"unknown","text":"I got bad reply from model. Please try again."}

def run(user_text):
    # "yes" to a plan shown last turn runs it; "november_rni" right after "which file?" and "2" or
    # "harsh patel" right after "which one?" finish that request, without the router
    for waiting in (answer_plan, answer_file, answer_pending):
        answer = waiting(user_text)

        if answer is not None:
            return answer

    history = []

    for i in range(5):
        already = ", ".join(history)

        result = decide(user_text, already)

        if not isinstance(result, dict) or "name" not in result:
            return "I got an incomplete reply from model. Please try again."

        if result['name'] == "done":
            return result.get('text')

        if result['name'] == "chain":
            return start_chain(result.get('steps'))

        tool = get_tool(result['name'])
        if tool is None or result['name'] == "unknown":
            return result.get('text')

        # "it" with no file named: the router writes "@last", the file made or found last is used
        filled, problem = with_last_file(result)

        if problem == FILE_QUESTION:
            return wait_for_file([result], chain=False)

        if problem:
            return problem

        result = filled

        func, problem = call_tool(result)

        if problem:
            return problem

        if tool.get('final'):
            return func

        history.append(result['name'] + " -> " + str(func))

    return func
