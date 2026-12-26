"""The buttons over the game, as FGA has them: start, stop, how far it is, and how it ended.

A round button stands at the bottom left of the emulator's window and moves with it. A tap opens the launcher with what is
decided for each run (group "run" of `app.SETTINGS`). While the harness works, the button shows the progress and offers to
stop. Everything goes through `App`; `python -m harness.app` shows it.

The screenshots come from inside the emulator, so the harness never sees these windows and they never catch its taps.
"""
from __future__ import annotations

import ctypes
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from collections.abc import Callable
from functools import lru_cache
from pathlib import PureWindowsPath
from typing import Any

import cv2
import numpy as np

Rect = tuple[int, int, int, int]  # left, top, right, bottom

# The dark colours of ui/app.css, as FGA's overlay is always dark
SURFACE, RAISED, LINE, TEXT, MUTED = "#062b33", "#123c46", "#2b6370", "#dcf3f8", "#93b5bd"
PRIMARY, ON_PRIMARY, GO, ON_GO, STOP, ON_STOP, BAD = "#8fcdff", "#00304b", "#56dbc5", "#00302a", "#cf6679", "#ffffff", "#ffb4ab"
CLEAR = "#04222a"  # not drawn at all; close to the surface, so that soft edges do not get a bright rim
FONT = "Malgun Gothic"

BUTTON, PILL, STOP_W, MARGIN, PANEL_W = 56, 116, 104, 12, 396  # at 100% scaling
TICK_MS, STATE_MS = 120, 1000
DRAG = 6  # pixels before a tap becomes a drag
EMULATORS = {"mumunxdevice.exe", "mumuplayer.exe", "nemuplayer.exe", "dnplayer.exe", "ld9boxheadless.exe", "hd-player.exe",
             "nox.exe", "memu.exe"}
MODES = {"farm": "반복 파밍", "battle": "지금 전투", "story": "스토리"}
SCANS = ("scan", "update")  # as in app.py
MODE_HELP = {"farm": "고른 퀘스트를 정한 횟수만큼 반복합니다", "battle": "지금 화면의 전투를 끝까지 진행합니다",
             "story": "다음 스토리를 찾아 전투와 대화를 이어 갑니다"}


# -- what to say --------------------------------------------------------------------------------
def badge(state: dict[str, Any]) -> tuple[str, str]:
    """The two lines on the button while the harness works."""
    p, mode = state.get("progress") or {}, state["mode"]
    if mode in SCANS:
        return "스캔 중", "계정 읽기"
    turn = f"{p['wave']}웨이브 {p['turn']}턴" if p.get("turn") else "이동 중"
    if mode == "battle":
        return "전투 중", turn
    done = p.get("battles", 0)
    return (f"{done}/{p['goal']}판" if p.get("goal") else f"{done}판"), turn


def summary(state: dict[str, Any]) -> tuple[str, str, str]:
    """Title, reason and numbers of a run that has ended."""
    p, mode = state.get("progress") or {}, state["last_mode"]
    reason = p.get("result") or "끝났습니다"
    if mode in SCANS:
        return "계정 스캔", reason, ""
    numbers = [] if mode == "battle" else [f"전투 {p.get('battles', 0)}판"]
    return MODES.get(mode, "실행"), reason, ", ".join([*numbers, f"사과 {p.get('apples', 0)}개 사용"] if mode == "farm" else numbers)


# -- where to stand -----------------------------------------------------------------------------
def button_at(area: Rect, size: int, at: tuple[float, float], margin: int, width: int = 0) -> tuple[int, int]:
    """The upper left corner of the round button. `at` goes from 0 to 1 over the area, so that the button keeps its place
    when the emulator is resized. With more `width` it grows to the right, as long as there is room."""
    left, top, right, bottom = area
    room = max(0, right - left - size - 2 * margin), max(0, bottom - top - size - 2 * margin)
    x, y = left + margin + round(room[0] * at[0]), top + margin + round(room[1] * at[1])
    return max(left + margin, min(x, right - margin - max(size, width))), y


def share_of(area: Rect, size: int, corner: tuple[int, int], margin: int) -> tuple[float, float]:
    """The opposite of `button_at`, for a button that was dragged to `corner`."""
    left, top, right, bottom = area
    room = max(1, right - left - size - 2 * margin), max(1, bottom - top - size - 2 * margin)
    return tuple(min(1.0, max(0.0, (c - o - margin) / r)) for c, o, r in zip(corner, (left, top), room))


def panel_at(area: Rect, button: Rect, size: tuple[int, int], gap: int) -> tuple[int, int]:
    """Above the button if it fits there, else beside it, and inside the area as far as possible."""
    left, top, right, bottom = area
    w, h = size
    if button[1] - gap - h >= top:
        x, y = button[0], button[1] - gap - h
    else:
        x, y = button[2] + gap, button[3] - h
        if x + w > right:
            x = button[0] - gap - w
    return max(left + gap, min(x, right - gap - w)), max(top + gap, min(y, bottom - gap - h))


# -- the emulator's window ----------------------------------------------------------------------
class EmulatorWindow:
    """Finds the emulator and keeps our windows right above it: over the game, but not over anything that covers the game."""

    def __init__(self) -> None:
        from ctypes import wintypes as w

        self._user, self._kernel, self._dwm = (ctypes.WinDLL(n) for n in ("user32", "kernel32", "dwmapi"))
        self._callback = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        for name, args, result in (
                ("EnumWindows", [self._callback, w.LPARAM], w.BOOL), ("IsWindowVisible", [w.HWND], w.BOOL),
                ("IsIconic", [w.HWND], w.BOOL), ("GetWindowThreadProcessId", [w.HWND, ctypes.POINTER(w.DWORD)], w.DWORD),
                ("GetForegroundWindow", [], w.HWND), ("GetAncestor", [w.HWND, w.UINT], w.HWND),
                ("GetWindow", [w.HWND, w.UINT], w.HWND), ("GetDpiForWindow", [w.HWND], w.UINT),
                ("GetWindowLongW", [w.HWND, ctypes.c_int], w.LONG),
                ("SetWindowPos", [w.HWND, w.HWND, *[ctypes.c_int] * 4, w.UINT], w.BOOL)):
            function = getattr(self._user, name)
            function.argtypes, function.restype = args, result
        self._kernel.OpenProcess.argtypes, self._kernel.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
        self._kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        self._kernel.CloseHandle.argtypes = [w.HANDLE]
        self._dwm.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
        self._dwm.DwmSetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
        self._types, self.hwnd = w, None

    def _program(self, hwnd: int) -> str:
        w = self._types
        pid = w.DWORD()
        self._user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        process = self._kernel.OpenProcess(0x1000, False, pid.value)  # only its name may be asked with this
        if not process:
            return ""
        try:
            name, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
            ok = self._kernel.QueryFullProcessImageNameW(process, 0, name, ctypes.byref(size))
            return PureWindowsPath(name.value).name.lower() if ok else ""
        finally:
            self._kernel.CloseHandle(process)

    def _bounds(self, hwnd: int) -> Rect:
        rect = self._types.RECT()  # without the invisible border that GetWindowRect includes
        self._dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect))
        return rect.left, rect.top, rect.right, rect.bottom

    def find(self) -> int | None:
        """The front one, if there are several."""
        found: list[int] = []

        def look(hwnd: int, _: int) -> bool:
            if self._user.IsWindowVisible(hwnd) and self._program(hwnd) in EMULATORS:
                left, top, right, bottom = self._bounds(hwnd)
                if self._user.IsIconic(hwnd) or right - left >= 320 and bottom - top >= 180:  # not a tool bar
                    found.append(hwnd)
            return not found

        self._user.EnumWindows(self._callback(look), 0)
        self.hwnd = found[0] if found else None
        return self.hwnd

    def area(self) -> Rect | None:
        """Where the emulator is. An empty one if it is minimised, None if it is not open."""
        if not (self.hwnd and self._user.IsWindowVisible(self.hwnd)) and not self.find():
            return None
        return (0, 0, 0, 0) if self._user.IsIconic(self.hwnd) else self._bounds(self.hwnd)

    def scale(self) -> float:
        return (self._user.GetDpiForWindow(self.hwnd) or 96) / 96 if self.hwnd else 1.0

    def _root(self, hwnd: int | None) -> int | None:
        return self._user.GetAncestor(hwnd, 2) if hwnd else None

    def round_corners(self, window: tk.Misc) -> None:
        """Windows 11 does it, with a shadow. Earlier ones ignore this."""
        value = ctypes.c_int(2)
        self._dwm.DwmSetWindowAttribute(self._root(window.winfo_id()), 33, ctypes.byref(value), ctypes.sizeof(value))

    def stay_above(self, windows: list[tk.Misc]) -> None:
        ours = [self._root(w.winfo_id()) for w in windows]
        front = self._root(self._user.GetForegroundWindow())
        if not self.hwnd or front == self.hwnd or front in ours:
            for hwnd in ours:
                if not self._user.GetWindowLongW(hwnd, -20) & 0x8:  # not "topmost" yet
                    self._put(hwnd, -1)
            return
        above, hwnd = [], self.hwnd
        for _ in ours:
            hwnd = self._user.GetWindow(hwnd, 3) if hwnd else None
            above.append(hwnd)
        if set(above) != set(ours):
            for hwnd in ours:
                self._put(hwnd, self._user.GetWindow(self.hwnd, 3) or 0)

    def _put(self, hwnd: int, after: int) -> None:
        self._user.SetWindowPos(hwnd, after, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)  # neither size, place nor focus change


class NoEmulatorWindow:
    """On other systems the button stands at the corner of the screen."""
    hwnd = None

    def area(self) -> None:
        return None

    def scale(self) -> float:
        return 1.0

    def round_corners(self, window: tk.Misc) -> None:
        return

    def stay_above(self, windows: list[tk.Misc]) -> None:
        for window in windows:
            window.attributes("-topmost", True)


# -- drawing ------------------------------------------------------------------------------------
def _bgr(colour: str) -> np.ndarray:
    return np.array([int(colour[i:i + 2], 16) for i in (5, 3, 1)], np.float32)


@lru_cache(maxsize=256)
def _picture(w: int, h: int, radius: int, fill: str, behind: str, border: str, icon: str, ink: str) -> bytes:
    """A shape with soft edges, which Tk cannot draw itself, as PNG."""
    n = 4
    size = (h * n, w * n)

    def rounded(inset: int) -> np.ndarray:
        mask, r = np.zeros(size, np.uint8), max(0, radius * n - inset)
        x1, y1, x2, y2 = inset, inset, size[1] - 1 - inset, size[0] - 1 - inset
        cv2.rectangle(mask, (x1 + r, y1), (x2 - r, y2), 255, -1)
        cv2.rectangle(mask, (x1, y1 + r), (x2, y2 - r), 255, -1)
        for x in (x1 + r, x2 - r):
            for y in (y1 + r, y2 - r):
                cv2.circle(mask, (x, y), r, 255, -1)
        return mask

    image = np.full((*size, 3), _bgr(behind), np.float32)
    image[rounded(0) > 0] = _bgr(border or fill)
    if border:
        image[rounded(round(1.5 * n)) > 0] = _bgr(fill)
    # The icons of FGA (Material), 24 units wide, in the middle of a square at the left end
    u, cx, cy = h * n * 0.5 / 24, h * n / 2, h * n / 2
    shapes = {"play": [[(8, 5.14), (8, 19.14), (19, 12.14)]], "stop": [[(6, 6), (18, 6), (18, 18), (6, 18)]]}
    for shape in shapes.get(icon, ()):
        points = np.array([(cx + (x - 12) * u, cy + (y - 12) * u) for x, y in shape])
        cv2.fillPoly(image, [np.round(points).astype(np.int32)], _bgr(ink).tolist())
    small = cv2.resize(image, (w, h), interpolation=cv2.INTER_AREA)
    return cv2.imencode(".png", np.round(small).astype(np.uint8))[1].tobytes()


# -- the windows --------------------------------------------------------------------------------
def _tk() -> tk.Tk:
    """Tk reads about 40 script files to start. Now and then Windows does not let it read one of them at once."""
    for _ in range(4):
        try:
            return tk.Tk()
        except tk.TclError as exc:
            if ".tcl" not in str(exc) and "tcl_" not in str(exc):
                raise
            time.sleep(0.2)
    return tk.Tk()


class Overlay:
    """`url`: where the settings page is. `emulator` tells where to stand."""

    def __init__(self, app: Any, url: str, emulator: Any = None, open_page: Callable[[str], Any] = webbrowser.open) -> None:
        if sys.platform == "win32":
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)  # real pixels, sharp text. Refused if already set
        self.app, self.url, self._open_page = app, url, open_page
        self.emulator = emulator or (EmulatorWindow() if sys.platform == "win32" else NoEmulatorWindow())
        self.emulator.area()
        self.scale = self.emulator.scale()
        self.at = (0.0, 1.0)  # bottom left, as in FGA
        self.mode, self.state = "farm", app.state()
        self.starting = self.asking = self.hidden = False
        self._done: queue.Queue[Callable[[], None]] = queue.Queue()
        self._images: dict[tuple, tk.PhotoImage] = {}

        self.root = _tk()
        self.root.withdraw()
        self.button = self._window()
        self.button.configure(bg=CLEAR)
        if sys.platform == "win32":
            self.button.attributes("-transparentcolor", CLEAR)
        self.canvas = tk.Canvas(self.button, bg=CLEAR, highlightthickness=0, cursor="hand2")
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<ButtonPress-3>", self._menu)
        self.canvas.bind("<Enter>", lambda e: self.button.attributes("-alpha", 1.0))
        self.canvas.bind("<Leave>", lambda e: self._fade())
        self.panel: tk.Toplevel | None = None
        self._grab: tuple[int, int, int, int] | None = None
        self._drawn: Any = None
        self._draw()
        self.root.after(0, self._tick)
        self.root.after(STATE_MS, self._look)

    def run(self) -> None:
        self.root.mainloop()

    def close(self) -> None:
        self.root.destroy()

    # -- helpers --------------------------------------------------------------------------------
    def px(self, n: float) -> int:
        return round(n * self.scale)

    def _window(self) -> tk.Toplevel:
        window = tk.Toplevel(self.root, bg=SURFACE)
        window.overrideredirect(True)
        return window

    def image(self, w: int, h: int, radius: int, fill: str, behind: str, border: str = "", icon: str = "", ink: str = "") -> tk.PhotoImage:
        key = (w, h, radius, fill, behind, border, icon, ink)
        if key not in self._images:
            self._images[key] = tk.PhotoImage(master=self.root, data=_picture(*key))
        return self._images[key]

    def font(self, size: int, bold: bool = False) -> tuple:
        return (FONT, -self.px(size), "bold" if bold else "normal")

    def _work(self, work: Callable[[], Any], then: Callable[[Any, Exception | None], None]) -> None:
        """Do what takes a while without freezing the windows."""
        def go() -> None:
            try:
                value, error = work(), None
            except Exception as exc:  # shown to the user
                value, error = None, exc
            self._done.put(lambda: then(value, error))
        threading.Thread(target=go, daemon=True).start()

    # -- following the game ---------------------------------------------------------------------
    def _area(self) -> Rect:
        """An empty one if there is nothing to stand on."""
        area = self.emulator.area()
        return area if area is not None else (0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight() - self.px(48))

    def _tick(self) -> None:
        while not self._done.empty():
            self._done.get()()
        self._place()
        self.root.after(TICK_MS, self._tick)

    def _place(self) -> None:
        area = self._area()
        windows = [w for w in (self.button, self.panel) if w]
        if area[2] <= area[0]:
            if not self.hidden:
                self.hidden = True
                for window in windows:
                    window.withdraw()
            return
        if self.hidden:
            self.hidden = False
            for window in windows:
                window.deiconify()
        if self._grab is None:
            size = self._size
            x, y = button_at(area, size[1], self.at, self.px(MARGIN), size[0])
            self._move(self.button, x, y)
            if self.panel:
                wanted = self.panel.winfo_reqwidth(), self.panel.winfo_reqheight()
                self._move(self.panel, *panel_at(area, (x, y, x + size[0], y + size[1]), wanted, self.px(8)))
        self.emulator.stay_above(windows)

    @staticmethod
    def _move(window: tk.Toplevel, x: int, y: int) -> None:
        if (window.winfo_x(), window.winfo_y()) != (x, y):
            window.geometry(f"+{x}+{y}")

    # -- the state of the harness ---------------------------------------------------------------
    def _look(self) -> None:
        self.refresh()
        self.root.after(STATE_MS, self._look)

    def refresh(self) -> None:
        before, self.state = self.state, self.app.state()
        if self.state["running"] and not before["running"]:  # perhaps the scan of the settings page
            self.close_panel()
        if before["running"] and not self.state["running"]:
            self.asking = False
            if not (self.state.get("progress") or {}).get("result"):
                self.state["running"] = True  # its last lines are still on their way
                return
            self.show_result()
        self._draw()

    # -- the button -----------------------------------------------------------------------------
    @property
    def busy(self) -> bool:
        return self.state["running"] or self.starting

    def _draw(self) -> None:
        lines = ("시작 중", "모델 켜는 중") if self.starting else badge(self.state) if self.busy else ("", "")
        look = (self.busy, lines, self.asking)
        if look == self._drawn:
            return
        self._drawn = look
        c, h = self.canvas, self.px(BUTTON)
        c.delete("all")
        w = self.px(PILL) if self.busy else h
        full = w + (self.px(STOP_W) if self.asking else 0)
        if self.asking:  # comes out from under the button, as in FGA
            c.create_image(0, 0, anchor="nw", image=self.image(full, h, h // 2, STOP, CLEAR))
            c.create_text((w + full) / 2 - self.px(2), h / 2, text="멈추기", fill=ON_STOP, font=self.font(15, True))
        behind = STOP if self.asking else CLEAR
        if self.busy:
            left = self.image(w, h, h // 2, SURFACE, behind, LINE)
            if self.asking:  # only its right end lies on the red part
                c.create_image(0, 0, anchor="nw", image=self.image(w, h, h // 2, SURFACE, CLEAR, LINE))
                right = tk.PhotoImage(master=self.root, width=h // 2, height=h)
                right.tk.call(right, "copy", left, "-from", w - h // 2, 0, w, h)
                self._images[("right",)] = right
                c.create_image(w - h // 2, 0, anchor="nw", image=right)
            else:
                c.create_image(0, 0, anchor="nw", image=left)
            c.create_text(w / 2, h / 2 - self.px(9), text=lines[0], fill=TEXT, font=self.font(16, True))
            c.create_text(w / 2, h / 2 + self.px(11), text=lines[1], fill=MUTED, font=self.font(12))
        else:
            c.create_image(0, 0, anchor="nw", image=self.image(h, h, h // 2, SURFACE, CLEAR, LINE, "play", TEXT))
        c.configure(width=full, height=h)
        self._size = (full, h)
        self._fade()

    def _fade(self) -> None:
        self.button.attributes("-alpha", 0.7 if self.busy and not self.asking else 1.0)

    def _press(self, event: tk.Event) -> None:
        self._grab = event.x_root, event.y_root, self.button.winfo_x(), self.button.winfo_y()

    def _drag(self, event: tk.Event) -> None:
        if self._grab is None:
            return
        dx, dy = event.x_root - self._grab[0], event.y_root - self._grab[1]
        if max(abs(dx), abs(dy)) >= DRAG:
            self._move(self.button, self._grab[2] + dx, self._grab[3] + dy)

    def _release(self, event: tk.Event) -> None:
        if self._grab is None:  # the press did not reach the button
            return
        dx, dy = event.x_root - self._grab[0], event.y_root - self._grab[1]
        corner, self._grab = (self._grab[2] + dx, self._grab[3] + dy), None
        if max(abs(dx), abs(dy)) >= DRAG:
            self.at = share_of(self._area(), self._size[1], corner, self.px(MARGIN))
        else:
            self.tap(stop=self.asking and event.x > self.px(PILL))
        self._place()

    def tap(self, stop: bool = False) -> None:
        if self.starting:
            return
        if stop:
            self.asking = False
            self._work(self.app.stop, lambda _, error: self.refresh())
        elif self.busy:
            self.asking = not self.asking  # one tap never stops a run
        elif self.panel:
            self.close_panel()
        else:
            self.show_launcher()
        self._draw()

    def _menu(self, event: tk.Event) -> None:
        menu = tk.Menu(self.root, tearoff=False)
        menu.add_command(label="설정 열기", command=self.open_settings)
        menu.add_command(label="버튼을 제자리로", command=lambda: setattr(self, "at", (0.0, 1.0)))
        menu.add_separator()
        menu.add_command(label="라플라스 끝내기", command=self.close)
        menu.tk_popup(event.x_root, event.y_root)

    def open_settings(self) -> None:
        self._open_page(f"{self.url}#settings")

    # -- the panel ------------------------------------------------------------------------------
    def close_panel(self) -> None:
        if self.panel:
            self.panel.destroy()
            self.panel = None

    def _open(self, title: str) -> tk.Frame:
        self.close_panel()
        self.panel = self._window()
        self.panel.withdraw()  # until it is complete and in its place
        self.panel.bind("<Escape>", lambda e: self.close_panel())
        body = tk.Frame(self.panel, bg=SURFACE, padx=self.px(18), pady=self.px(14))
        body.pack(fill="both", expand=True)
        tk.Frame(body, bg=SURFACE, width=self.px(PANEL_W - 36)).pack()  # the width
        self._text(body, title, 18, bold=True).pack(anchor="w")
        return body

    def _ready(self) -> None:
        self.panel.update_idletasks()
        self._place()
        if not self.hidden:
            self.panel.deiconify()
            self.emulator.round_corners(self.panel)

    def _text(self, parent: tk.Misc, text: str, size: int = 13, colour: str = TEXT, bold: bool = False) -> tk.Label:
        return tk.Label(parent, text=text, bg=SURFACE, fg=colour, font=self.font(size, bold), justify="left", anchor="w",
                        wraplength=self.px(PANEL_W - 36), padx=0, pady=0)

    def _pill(self, parent: tk.Misc, text: str, onclick: Callable[[], None], look: tuple[str, str, str], width: int = 0,
              height: int = 34, bold: bool = False, size: int = 14) -> tk.Label:
        """A button. `look`: colours of the shape, its border and the text."""
        font = self.font(size, bold)
        measured = int(self.root.tk.call("font", "measure", font, text))
        label = tk.Label(parent, text=text, font=font, compound="center", bd=0, padx=0, pady=0, bg=SURFACE, cursor="hand2")
        label.size = (self.px(width) or measured + self.px(24), self.px(height))
        self._paint(label, look)
        label.bind("<Button-1>", lambda e: onclick())
        return label

    def _paint(self, label: tk.Label, look: tuple[str, str, str]) -> None:
        w, h = label.size
        label.configure(image=self.image(w, h, self.px(8), look[0], SURFACE, look[1]), fg=look[2])

    def _chips(self, parent: tk.Misc, options: dict[str, str], picked: Any, onpick: Callable[[Any], bool]) -> tk.Frame:
        """One of the options, or some of them if `picked` is a list. `onpick` returns False if it was not accepted."""
        row, now, labels = tk.Frame(parent, bg=SURFACE), [picked], {}
        many = isinstance(picked, list)

        def show() -> None:
            for value, label in labels.items():
                on = value in now[0] if many else value == now[0]
                self._paint(label, (PRIMARY, PRIMARY, ON_PRIMARY) if on else (SURFACE, LINE, TEXT))

        def pick(value: str) -> None:
            before = now[0]
            now[0] = ([v for v in before if v != value] if value in before else [*before, value]) if many else value
            if now[0] != before and onpick(now[0]) is False:
                now[0] = before
            show()

        for value, text in options.items():
            labels[value] = self._pill(row, text, lambda v=value: pick(v), (SURFACE, LINE, TEXT))
            labels[value].pack(side="left", padx=(0, self.px(6)))
        show()
        return row

    def _number(self, parent: tk.Misc, label: str, value: int, low: int, high: int, onchange: Callable[[int], bool]) -> tk.Frame:
        row, now = tk.Frame(parent, bg=SURFACE), [value]
        self._text(row, label, 14).pack(side="left")
        entry = tk.Entry(row, width=4, justify="center", bg=RAISED, fg=TEXT, insertbackground=TEXT, relief="flat", bd=0,
                         font=self.font(16, True), highlightthickness=0)

        def show() -> None:
            entry.delete(0, "end")
            entry.insert(0, str(now[0]))

        def change(to: int) -> None:
            before, now[0] = now[0], min(high, max(low, to))
            if now[0] != before and onchange(now[0]) is False:
                now[0] = before
            show()

        def typed(event: Any = None) -> None:
            text = entry.get().strip()
            change(int(text) if text.isascii() and text.isdigit() else now[0])

        entry.bind("<Return>", typed)
        entry.bind("<FocusOut>", typed)
        entry.bind("<Button-1>", lambda e: entry.focus_force())  # windows without a frame do not get it by themselves
        row.commit = typed  # before a run starts, whatever was typed counts
        look = (RAISED, "", PRIMARY)
        self._pill(row, "+", lambda: (typed(), change(now[0] + 1)), look, 40, size=20).pack(side="right")
        entry.pack(side="right", padx=self.px(4), ipady=self.px(4))
        self._pill(row, "−", lambda: (typed(), change(now[0] - 1)), look, 40, size=20).pack(side="right")
        show()
        return row

    def _buttons(self, body: tk.Frame, text: str, onclick: Callable[[], None], links: bool = True) -> tk.Label:
        main = self._pill(body, text, onclick, (GO, GO, ON_GO), PANEL_W - 36, 46, True, 16)
        main.pack(pady=(self.px(14), 0))
        if not links:
            return main
        row = tk.Frame(body, bg=SURFACE)
        row.pack(fill="x", pady=(self.px(8), 0))
        look = (SURFACE, SURFACE, PRIMARY)
        self._pill(row, "설정 열기", self.open_settings, look).pack(side="left")
        self._pill(row, "닫기", self.close_panel, look).pack(side="right")
        return main

    def show_launcher(self, trouble: str = "") -> None:
        """What to do and how often. The rest is on the settings page."""
        body = self._open("무엇을 할까요?")
        trouble = trouble or self.state.get("problem") or ""
        if self.state.get("problem"):
            self._text(body, trouble, colour=BAD).pack(anchor="w", pady=(self.px(10), 0))
            self._buttons(body, "다시 확인", lambda: (self.refresh(), self.show_launcher()))
            return self._ready()
        items = {i["key"]: i for g in self.app.settings()["groups"] if g["place"] == "overlay" for i in g["items"]}
        commits: list[Callable[[], None]] = []

        def complain(text: str) -> None:
            error.configure(text=text)
            error.pack(anchor="w", pady=(self.px(12), 0), before=go) if text else error.pack_forget()

        def save(key: str, value: Any) -> bool:
            try:
                self.app.change_settings({key: value})
            except ValueError as exc:
                complain(str(exc))
                return False
            items[key]["value"] = value
            complain("")
            layout()
            return True

        def choose(mode: str) -> None:
            self.mode = mode
            layout()

        def options(key: str) -> dict[str, str]:
            return {o["value"]: o["label"].removesuffix(" 사과") for o in items[key]["options"]}

        def number(parent: tk.Misc, key: str, label: str) -> tk.Frame:
            i = items[key]
            row = self._number(parent, label, i["value"], i["min"], i["max"], lambda n: save(key, n))
            commits.append(row.commit)
            return row

        def titled(text: str) -> tk.Frame:
            part = tk.Frame(farm, bg=SURFACE)
            part.pack(fill="x", pady=(self.px(14), 0))
            self._text(part, text, 13, MUTED).pack(anchor="w", pady=(0, self.px(6)))
            return part

        self._chips(body, MODES, self.mode, choose).pack(anchor="w", pady=(self.px(12), 0))
        about = self._text(body, "", colour=MUTED)
        about.pack(anchor="w", pady=(self.px(8), 0))
        farm = tk.Frame(body, bg=SURFACE)
        repeat = number(farm, "farm.runs", "반복 횟수")
        repeat.pack(fill="x", pady=(self.px(14), 0))
        endless = self._text(farm, "AP가 떨어질 때까지 계속합니다", colour=MUTED)
        apples = titled("AP가 부족하면 먹을 사과")
        self._chips(apples, options("farm.refill_apple"), items["farm.refill_apple"]["value"],
                    lambda v: save("farm.refill_apple", v)).pack(anchor="w")
        most = number(apples, "farm.max_refills", "최대 개수")
        never = self._text(apples, "0개라서 먹지 않습니다", colour=MUTED)
        self._chips(titled("이럴 때 정지"), options("policy.stop_on"), list(items["policy.stop_on"]["value"]),
                    lambda v: save("policy.stop_on", v)).pack(anchor="w")
        end = tk.Frame(body, bg=SURFACE)
        end.pack(fill="x")

        def layout() -> None:
            about.configure(text=MODE_HELP[self.mode])
            farm.pack(fill="x", before=end) if self.mode == "farm" else farm.pack_forget()
            endless.pack_forget() if items["farm.runs"]["value"] else endless.pack(anchor="w", after=repeat)
            eats, limit = items["farm.refill_apple"]["value"] != "none", items["farm.max_refills"]["value"]
            most.pack(fill="x", pady=(self.px(8), 0)) if eats else most.pack_forget()
            never.pack(anchor="w") if eats and not limit else never.pack_forget()

        def start() -> None:
            for commit in commits:
                commit()
            if not error.cget("text"):
                self.start()

        go = self._buttons(end, "시작", start)
        error = self._text(end, "", colour=BAD)
        complain(trouble)
        layout()
        self._ready()

    def start(self) -> None:
        self.close_panel()
        self.starting = True
        self._draw()

        def then(state: Any, error: Exception | None) -> None:
            self.starting = False
            if error:
                self.show_launcher(str(error))
            else:
                self.state = state
            self._draw()

        self._work(lambda: self.app.run(self.mode), then)

    def show_result(self) -> None:
        title, reason, numbers = summary(self.state)
        body = self._open(title)
        self._text(body, reason, 15).pack(anchor="w", pady=(self.px(10), 0))
        if numbers:
            self._text(body, numbers, colour=MUTED).pack(anchor="w", pady=(self.px(4), 0))
        self._buttons(body, "확인", self.close_panel, links=False)
        self._ready()
