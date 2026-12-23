"""The computer's own folder window, opened by the app for one of its pages. A browser's own picker
never says a folder's full path.

Only Windows has one here. Elsewhere, or where it can't open, the page uses its own list of folders
(`browse.py`). The window runs in a process of its own: Tk wants a main thread, and the app has to
keep answering while it is open. This file is that process too.
"""

import secrets
import subprocess
import sys
import threading
from importlib.util import find_spec
from pathlib import Path

from fastapi import FastAPI, Form, Header, HTTPException

_LIMIT = 600  # seconds; a window forgotten behind others is closed in the end


class Unavailable(Exception):
    """No folder window can be opened here."""


def ask(title: str, start: str) -> str:
    """The folder chosen in the window, or "" if it was cancelled. Raises `Unavailable`."""
    if sys.platform != "win32" or find_spec("tkinter") is None:
        raise Unavailable
    try:
        done = subprocess.run(
            [sys.executable, "-I", __file__, title, start],
            capture_output=True,
            encoding="utf-8",
            timeout=_LIMIT,
        )
    except subprocess.TimeoutExpired:
        return ""
    except (OSError, ValueError) as error:
        raise Unavailable from error
    if done.returncode != 0:  # such as where there is no desktop to show it on
        raise Unavailable
    return done.stdout.strip()


def add_folder_window(app: FastAPI, secret: str) -> None:
    """It takes the key, as listing folders does: only the app's own pages may open a window."""
    opened = threading.Lock()

    # Not `async`, so that waiting for the window holds one thread and not the whole app.
    @app.post("/folder-window")
    def folder_window(
        title: str = Form(""), start: str = Form(""), x_vw_key: str = Header("")
    ) -> dict[str, str]:
        if not secrets.compare_digest(x_vw_key.encode(), secret.encode()):
            raise HTTPException(403, "Reload the page, then try again.")
        if not opened.acquire(blocking=False):
            return {"status": "open"}
        try:
            chosen = ask(title[:80], start)
        except Unavailable:
            return {"status": "unavailable"}
        finally:
            opened.release()
        if not chosen:
            return {"status": "cancelled"}
        return {"status": "chosen", "path": str(Path(chosen))}  # with this system's separators


def _nearest(start: str) -> str:
    """`start`, or the closest folder above it that exists, or else the home folder."""
    try:
        path = Path(start.strip().strip('"')).expanduser()
        if start.strip() and path.is_absolute():
            for each in (path, *path.parents):
                if each.is_dir():
                    return str(each)
    except (OSError, RuntimeError, ValueError):
        pass
    return str(Path.home())


def _show(title: str, start: str) -> None:
    import tkinter
    from tkinter import filedialog

    if sys.platform == "win32":  # or Windows stretches the window, and it is blurred
        import ctypes

        ctypes.windll.user32.SetProcessDPIAware()
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)  # so that the window isn't behind the browser
    root.focus_force()
    chosen = filedialog.askdirectory(
        parent=root, title=title, initialdir=_nearest(start), mustexist=True
    )
    root.destroy()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(chosen or "")


if __name__ == "__main__":
    _show(*sys.argv[1:3])
