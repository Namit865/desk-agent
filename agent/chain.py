import re
import time
from pathlib import Path

from tools import outputs
from tools.contacts import words
from tools.registry import call_tool, get_tool
from tools.whatsapp import CANCEL, DELIVERED, YES

# One sentence, many steps: "take my latest screenshot, change 2026 to 2027, make it a pdf and
# send it to harsh bhai". The router writes the steps in order, and "@1" in a step is the file
# step 1 made or found: each step works on the file the step before really saved, never on a
# guess from a name. The plan is shown first, and a plan that sends anything to anyone waits
# for a yes before its first step runs.

MAX_STEPS = 6
NOT_STEPS = {"chain", "done", "unknown"}
# steps that make or find a file a later step can use
GIVES_FILE = {"edit_file", "convert_file", "pdf_to_word", "summarize_document", "deep_research", "find_files", "ask_files"}
SENDS = {"send_whatsapp"}       # steps that reach another person
ANSWER_WITHIN = 300             # seconds a plan waits for its yes
GO = YES | {"go", "start", "run it", "yes go ahead", "yes do it", "yes please", "ok do it", "haan karo", "kar do"}
# "@1", "@ 2", "@step3", "@previous": a step's file; "@last": the file made or found before this request
REFERENCE = re.compile(r"@\s*(?:step\s*)?(\d+|prev|previous)", re.I)
LAST_FILE = re.compile(r"@\s*last", re.I)

pending = None      # {"steps": [...], "since": time}: a plan waiting for its yes

def reference(value, n):
    # the step number a value of step n points at; None for a plain name
    match = REFERENCE.fullmatch(str(value or "").strip())

    if not match:
        return None

    word = match.group(1).lower()

    return int(word) if word.isdigit() else n - 1

def with_last_file(step):
    # "@last" becomes the full path of the file made or found last: (step, None), or (None, why not)
    if not any(LAST_FILE.fullmatch(str(value or "").strip()) for value in step.values()):
        return step, None

    last = outputs.last_file()

    if last is None:
        return None, "Which file do you mean? Say its name."

    return {key: str(last) if LAST_FILE.fullmatch(str(value or "").strip()) else value for key, value in step.items()}, None

def check(steps):
    # (steps, None), or (None, why the plan cannot run): nothing runs unless every step can
    if not isinstance(steps, list) or not steps:
        return None, "The plan had no steps. Please say it again."

    if len(steps) > MAX_STEPS:
        return None, f"That is {len(steps)} steps; I run at most {MAX_STEPS} in one go. Split it in two."

    for n, step in enumerate(steps, 1):
        name = step.get("name") if isinstance(step, dict) else None

        if name in NOT_STEPS or get_tool(name) is None:
            return None, f"Step {n} is not something I can do ({name or step})."

        missing = [param for param in get_tool(name)["parameters"] if step.get(param) is None]

        if missing:
            return None, f"Step {n} ({name}) is missing {', '.join(missing)}. Please say it again."

        for value in step.values():
            ref = reference(value, n)

            if ref is not None and (not 1 <= ref < n or steps[ref - 1].get("name") not in GIVES_FILE):
                return None, f"Step {n} uses the file from step {ref}, which does not make one."

    # "@last" is the file from before this request: settled now, so a step's new file cannot change it
    steps = [with_last_file(step) for step in steps]
    problem = next((why for _, why in steps if why), None)

    return (None, problem) if problem else ([step for step, _ in steps], None)

def what(value, n):
    ref = reference(value, n)

    if ref is not None:
        return f"the file from step {ref}"

    path = Path(str(value or "")).expanduser()

    return path.name if path.is_absolute() and path.exists() else str(value or "")

def describe(step, n):
    name, text = step["name"], what(step.get("text"), n)

    if name == "edit_file":
        return f"Change {text}: {step.get('instruction')}" + (f", saved as {step['to']}" if step.get("to") else "")
    if name == "convert_file":
        return f"Convert {text} to {step.get('to')}"
    if name == "pdf_to_word":
        return f"Turn {text} into a Word file"
    if name == "summarize_document":
        return f"Summarize {text}"
    if name == "find_files":
        return f"Find {text}"
    if name == "ask_files":
        return f"Look in your files: {text}"
    if name == "open_file":
        return f"Open {text}"
    if name == "deep_research":
        return f"Research {text}"
    if name == "save_note":
        return f"Save a note: {text}"
    if name == "set_reminder":
        return f"Remind you at {step.get('when')}: {text}"
    if name == "send_whatsapp":
        direct = str(step.get("direct")).strip().lower() in ("true", "yes", "1")
        message = f' with the message "{step["message"]}"' if step.get("message") else ""
        how = ", directly" if direct else " (the chat opens with it ready, you press Enter)"
        return f"Send {text or 'a message'} to {step.get('to')} on WhatsApp{message}{how}"

    return f"{name.replace('_', ' ')}: {text}"

def plan_text(steps):
    return "\n".join(f"  {n}. {describe(step, n)}" for n, step in enumerate(steps, 1))

def start_chain(steps):
    global pending
    pending = None

    steps, problem = check(steps)

    if problem:
        return problem

    plan = "Plan:\n" + plan_text(steps)

    if any(step["name"] in SENDS for step in steps):
        pending = {"steps": steps, "since": time.monotonic()}
        return plan + "\nSay yes to start, or no."

    print(plan)

    return run_steps(steps)

def answer_plan(text):
    # called before the router: "yes" runs the plan waiting for it, "no" drops it; anything
    # else is a new request, and the plan is dropped
    global pending
    waiting, pending = pending, None

    if waiting is None or time.monotonic() - waiting["since"] > ANSWER_WITHIN:
        return None

    said = " ".join(words(text))

    if said in CANCEL:
        return "Okay, I did nothing."

    if said in GO:
        return run_steps(waiting["steps"])

    return None

def needed(steps, n):
    # does a later step use the file step n gives?
    return any(reference(value, k) == n for k, step in enumerate(steps, 1) if k > n for value in step.values())

def run_steps(steps):
    files = {}      # step number -> the file it made or found
    done = []

    for n, original in enumerate(steps, 1):
        step = dict(original)

        for key, value in original.items():
            ref = reference(value, n)

            if ref is not None:
                step[key] = str(files[ref])

        print(f"Step {n} of {len(steps)}: {describe(original, n)}...")
        before = len(outputs.recent)
        reply, problem = call_tool(step)
        made = [path for path in outputs.recent[before:] if path.exists()]

        if made:
            files[n] = made[0]

        done.append(f"{n}. {problem or reply}")

        if problem:
            return report(done, steps, n + 1, f"step {n} failed")

        if original["name"] in SENDS and not str(reply).startswith(DELIVERED):
            return report(done, steps, n + 1, f"step {n} did not reach the chat")

        if n not in files and needed(steps, n):
            return report(done, steps, n + 1, f"step {n} gave no file to use")

    return report(done, steps, len(steps) + 1, None)

def report(done, steps, next_step, why):
    rest = steps[next_step - 1:]

    if rest:
        done.append(f"Not done, because {why}: " + "; ".join(f"{k}. {describe(step, k)}" for k, step in enumerate(rest, next_step)))

    return "\n".join(done)
