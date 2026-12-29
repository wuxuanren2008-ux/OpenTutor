"""Windows launcher for OpenTutor. Serves only 127.0.0.1 and keeps private text out of logs."""
from __future__ import annotations
import ctypes
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import webbrowser

# Some packages expect these handles even in a windowed PyInstaller build.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import paths
import server
import store
import studio
import subscription
import connections


def find_browser():
    programs = [os.getenv("ProgramFiles(x86)"), os.getenv("ProgramFiles"), os.getenv("LOCALAPPDATA")]
    for app in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
        for root in filter(None, programs):
            filename = Path(root) / app
            if filename.is_file():
                return str(filename)
    return None


def foreground(pid, *, activate=True):
    """Activate the window owned by this installation. Never match unrelated tabs by title."""
    from ctypes import wintypes as w
    ui = ctypes.windll.user32
    callback = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    found = False

    @callback
    def visit(hwnd, _):
        nonlocal found
        owner = w.DWORD()
        ui.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and ui.IsWindowVisible(hwnd) and ui.GetWindowTextLengthW(hwnd) > 1:
            if activate:
                if ui.IsIconic(hwnd):
                    ui.ShowWindow(hwnd, 9)
                ui.SetForegroundWindow(hwnd)
            found = True
            return False
        return True

    ui.EnumWindows(visit, 0)
    return found


def single_instance(data):
    if os.name != "nt":
        return True
    marker = hashlib.sha256(str(data).casefold().encode()).hexdigest()[:20]
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel.CreateMutexW(None, 0, "Local\\OpenTutorV2_" + marker)
    if not handle or ctypes.get_last_error() != 183:
        return True  # Windows releases this process handle when OpenTutor exits.
    for _ in range(14):
        try:
            if foreground(int((data / "window.pid").read_text())):
                break
        except (ValueError, OSError):
            pass
        time.sleep(.25)
    return False


def _window_bounds():
    from ctypes import wintypes as w
    area = w.RECT()
    if os.name == "nt" and ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(area), 0):
        width, height = area.right - area.left, area.bottom - area.top
        if width <= 1390 or height <= 850:
            return ["--start-maximized"]
        left, top = area.left + (width - 1320)//2, area.top + max(0, (height - 885)//2)
        return ["--window-size=1320,%d" % min(height-10,885), "--window-position=%d,%d" % (left, top)]
    return ["--window-size=1320,885"]


def _profile_owner(profile):
    """Edge can relaunch or hand off --app to another process for this profile."""
    from ctypes import wintypes as w
    ui = ctypes.windll.user32
    find = ui.FindWindowExW
    find.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
    find.restype = w.HWND
    hwnd = find(-3, None, "Chrome_MessageWindow", str(profile))  # HWND_MESSAGE
    if not hwnd:
        return None
    owner = w.DWORD()
    ui.GetWindowThreadProcessId(w.HWND(hwnd), ctypes.byref(owner))
    return owner.value or None


def _watch_window(proc, data):
    """Keep the server alive for the actual app window, including browser handoffs."""
    marker = data / "window.pid"
    profile = data / "classroom-profile"
    started = time.monotonic()
    visible_at = None
    last_pid = None
    try:
        while True:
            running = proc.poll() is None
            pid = _profile_owner(profile) or (proc.pid if running else None)
            now = time.monotonic()
            if pid and foreground(pid, activate=False):
                if last_pid != pid:
                    marker.write_text(str(pid), encoding="ascii")
                    last_pid = pid
                visible_at = now
            elif visible_at is not None:
                # Allow a short gap during an Edge restart or app window recreation.
                if now - visible_at >= 1.8:
                    return True
            elif now - started >= (18 if running else 8):
                return False
            time.sleep(.35 if visible_at is not None else .14)
    finally:
        marker.unlink(missing_ok=True)


def run_window(data, url):
    browser = find_browser()
    if browser:
        args = [browser, "--app=" + url, "--user-data-dir=" + str(data / "classroom-profile"),
                *_window_bounds(), "--no-first-run", "--no-default-browser-check",
                "--disable-sync", "--disable-background-mode", "--disable-features=Translate,msEdgeSidebarV2"]
        try:
            proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            proc = None
        if proc:
            if os.name != "nt":
                proc.wait()
                return
            if _watch_window(proc, data):
                return
    if not webbrowser.open(url):
        raise OSError("没有找到可用浏览器。")
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(0, "课堂已在默认浏览器打开。学完后按确定关闭本机服务。", "OpenTutor", 64)
    else:
        threading.Event().wait()


def main():
    data = Path(paths.data_dir()).resolve()
    data.mkdir(exist_ok=True, parents=True)
    headless = os.environ.get("OPEN_TUTOR_HEADLESS") == "1" and bool(os.getenv("OPEN_TUTOR_DATA_DIR"))
    if not headless and not single_instance(data):
        return
    store.init()
    studio.init()
    httpd, port = server.pick_server(server.PORT)
    worker = threading.Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    try:
        if headless:
            # Self-test in a disposable data directory. No network shutdown endpoint.
            ready = data / "test.port"
            ready.write_text(str(port), encoding="ascii")
            while ready.is_file():
                time.sleep(.18)
        else:
            run_window(data, "http://127.0.0.1:%d/" % port)
    finally:
        connections.clear()
        subscription.shutdown()
        httpd.shutdown()
        httpd.server_close()
        studio.stop_all(wait=12)
        worker.join(2)


if __name__ == "__main__":
    try:
        main()
    except (Exception, SystemExit):
        if os.name == "nt" and os.getenv("OPEN_TUTOR_HEADLESS") != "1":
            ctypes.windll.user32.MessageBoxW(0, "无法启动。请解压到可写的本地目录，检查浏览器和端口后重试。", "OpenTutor", 16)
        raise SystemExit(1)
