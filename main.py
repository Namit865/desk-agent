from agent.loop import run
from tools import file_index, tidy
from tools.background import FILES, keep_running
from tools.reminder import keep_service_running, pending
from tools.voice import listen_once, speak

# reminders waiting to be shown need the service; after an update it may not be running yet
if pending():
    keep_service_running()

# the same for tidying Downloads and reading files, which the files service does
if tidy.has_work() or file_index.is_on():
    keep_running(FILES)

mode = "text"

while True:
    if mode == "text":
        print("type a request, or 'exit' to quit")
        user_text = input("You: ")

        if user_text.lower() == "exit":
            break

        if user_text.lower() == "":
            continue
        
        if user_text.lower() == "listen":
            mode = "voice"
            print("Voice mode on. Say text to switch back.")
            continue

    else:
        print("Listening... (say 'text' to switch back)")
        user_text = listen_once()

        if not user_text.strip():
            print("Didn't catch that, listening again.")
            continue

        print("You said: ",user_text)

        spoken = user_text.strip().lower().strip(".,!?")

        if len(spoken.split()) <= 3 and ("text" in spoken or "keyboard" in spoken):
            mode = "text"
            print("Text mode on.")
            continue

    result = run(user_text)

    # research ends with its source list: printed below, not read aloud web address by web address
    speak(result.split("\n\nSources:")[0])

    print("Agent: ",result)