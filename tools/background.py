from pathlib import Path
import os
import platform
import plistlib
import shutil
import subprocess
import sys

base_dir = Path(__file__).parent.parent

# Background services: small programs that keep running after main.py is closed, and start again
# at login, so they are back after a restart. One copy of each runs at a time: it holds a lock on
# a file, and the OS lets go of that lock when the program ends, even on a crash.
#   reminders   shows reminders when they fall due (tools/reminder_service.py)
#   files       keeps the file index up to date and tidies Downloads (tools/files_service.py)

DATA = base_dir / "data"
ICON = str(base_dir / "assets" / "message_logo.jpeg")

REMINDERS = {
    "script": base_dir / "tools" / "reminder_service.py",
    "lock": DATA / "reminder_service.lock",
    "log": DATA / "reminders.log",
    "label": "com.deskagent.reminders",     # macOS launchd
    "windows": "DeskAgentReminders",        # Windows Run entry
    "linux": "desk-agent-reminders",        # Linux autostart file
    "title": "Desk Agent reminders",
}
FILES = {
    "script": base_dir / "tools" / "files_service.py",
    "lock": DATA / "files_service.lock",
    "log": DATA / "files_service.log",
    "label": "com.deskagent.files",
    "windows": "DeskAgentFiles",
    "linux": "desk-agent-files",
    "title": "Desk Agent files",
}

def take_lock(path):
    # an open file the OS locks for this process; the OS lets go when the process ends, even on a crash
    DATA.mkdir(exist_ok=True)
    handle = open(path, "a+")

    try:
        if platform.system() == "Windows":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None

    return handle

def running(service):
    handle = take_lock(service["lock"])

    if handle is None:
        return True

    handle.close()
    return False

def windowless_python():
    # pythonw.exe runs without opening a console window on Windows
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return str(pythonw) if pythonw.exists() else sys.executable

def start(service):
    if running(service):
        return

    log = open(service["log"], "a")

    if platform.system() == "Windows":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        subprocess.Popen([windowless_python(), str(service["script"])], cwd=base_dir, stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=flags, close_fds=True)
    else:
        # its own session: closing the terminal does not take it down
        subprocess.Popen([sys.executable, str(service["script"])], cwd=base_dir, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)

    log.close()

def start_at_login(service):
    system = platform.system()

    if system == "Darwin":
        # a launchd agent: macOS starts it at every login, and again if it crashes
        plist = plistlib.dumps({
            "Label": service["label"],
            "ProgramArguments": [sys.executable, str(service["script"])],
            "WorkingDirectory": str(base_dir),
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
            "StandardOutPath": str(service["log"]),
            "StandardErrorPath": str(service["log"]),
        })
        path = Path.home() / "Library" / "LaunchAgents" / f"{service['label']}.plist"

        if path.exists() and path.read_bytes() == plist:
            return

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(plist)
        # load it into this login too; bootout first in case an older version is loaded
        domain = f"gui/{os.getuid()}"
        subprocess.run(["launchctl", "bootout", f"{domain}/{service['label']}"], capture_output=True)
        subprocess.run(["launchctl", "bootstrap", domain, str(path)], capture_output=True)

    elif system == "Windows":
        import winreg

        command = f'"{windowless_python()}" "{service["script"]}"'

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            winreg.SetValueEx(key, service["windows"], 0, winreg.REG_SZ, command)

    else:
        path = Path.home() / ".config" / "autostart" / f"{service['linux']}.desktop"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'[Desktop Entry]\nType=Application\nName={service["title"]}\nExec="{sys.executable}" "{service["script"]}"\nNoDisplay=true\nX-GNOME-Autostart-enabled=true\n')

def keep_running(service):
    try:
        start_at_login(service)
    except Exception as e:
        print(f"Could not set {service['title']} to start at login: {e}")

    start(service)

def notify(text):
    # a notification from the OS, titled Desk Agent
    system = platform.system()

    if system == "Windows":
        from win11toast import notify as toast
        toast("Desk Agent", text, icon=ICON)
    elif system == "Darwin":
        safe_text = text.replace("\\", "\\\\").replace('"', '\\"')
        script = f'display notification "{safe_text}" with title "Desk Agent"'
        subprocess.run(["osascript", "-e", script], check=False)
    elif shutil.which("notify-send"):
        # an argument list, no shell: quotes in the text cannot break the command
        subprocess.run(["notify-send", "Desk Agent", text], check=False)
    else:
        print(text)
