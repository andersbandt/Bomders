import os
import subprocess
import webbrowser
from threading import Timer

from app import create_app

app = create_app()

URL = "http://127.0.0.1:5000/"


def open_browser():
    # WSL: python's webbrowser module resolves to `gio`, which has no
    # working backend here and fails silently. Shell out to Windows'
    # explorer.exe instead, which opens the URL in the Windows default
    # browser. explorer.exe always exits 1 even on success, so its
    # return code is ignored. Falls back to webbrowser.open() on
    # native Linux where explorer.exe doesn't exist.
    try:
        subprocess.run(["explorer.exe", URL])
    except FileNotFoundError:
        webbrowser.open(URL)


if __name__ == "__main__":
    # debug=True runs Flask's reloader, which re-execs this script in a
    # child process with WERKZEUG_RUN_MAIN=true. Only open the browser
    # from that child so it doesn't happen twice.
    if os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        Timer(1.0, open_browser).start()
    app.run(host="127.0.0.1", port=5000, debug=True)
