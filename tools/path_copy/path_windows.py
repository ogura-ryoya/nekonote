"""Windows にだけある機能：コピーした中身の差し替え、裏で動くプログラムの開始と終了、自動で始める登録。"""
import contextlib
import ctypes
import hashlib
import os
import stat
import subprocess
import threading
import time
import winreg
from ctypes import wintypes

import path_core
import path_folder
from path_tip import PROC, Tip, WindowClass, use_real_pixels

WATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "path_watch.pyw")
_TEST = os.environ.get("NEKONOTE_HOME")  # 試すときは、普段使っているものと名前を分ける
NAME = "NekonotePathCopy" + ("-" + hashlib.sha256(_TEST.encode()).hexdigest()[:12] if _TEST else "")


def _version():
    """裏で動く側のファイルの中身から作る目印。1 文字でも変われば、別の版になる。"""
    mark = hashlib.sha256()
    for name in ("path_core.py", "path_folder.py", "path_tip.py", "path_windows.py", "path_watch.pyw"):
        with open(os.path.join(os.path.dirname(WATCH), name), "rb") as f:
            mark.update(f.read())
    return mark.hexdigest()[:16]


VERSION = _version()
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
POLICY = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"

TEXT = 13  # コピーした文字の種類
WM_CLOSE, WM_DESTROY, WM_CLIPBOARDUPDATE, WM_TIMER = 0x10, 0x2, 0x31D, 0x113
PROGRAM = "explorer.exe"  # このプログラムがコピーしたものだけを整える
KEY_C, CTRL_SHIFT = 0x43, 0x2 | 0x4
WITH, WITHOUT = (0x11, 0x10), (0x12, 0x5B, 0x5C)  # 一緒に押す Ctrl と Shift、押していたら別の操作になる Alt と Windows
WM_INPUT, WM_FOLDER = 0xFF, 0x8001  # キーが押された知らせと、開いているフォルダがわかった知らせ
WM_GETTEXT, WM_GETTEXTLENGTH, WM_COPYDATA = 0xD, 0xE, 0x4A
REMOVE, CLEAR, COPY, ORDER = 1, 2, 3, 4  # 画面から裏のプログラムへの頼みごと
OTHER = ["?"]  # 今コピーしているものが、ここで整えたものではない
LOOK = 0.3  # フォルダかどうかを確かめるのを待つ秒数
MESSAGE_ONLY = wintypes.HWND(-3)  # 画面に出ない窓の置き場所

user = ctypes.WinDLL("user32", use_last_error=True)
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
P, H, U = ctypes.c_void_p, wintypes.HWND, wintypes.UINT


def _define(library, name, result, *args):
    function = getattr(library, name)
    function.restype, function.argtypes = result, args


_define(user, "OpenClipboard", wintypes.BOOL, H)
_define(user, "GetClipboardData", P, U)
_define(user, "SetClipboardData", P, U, P)
_define(user, "GetClipboardOwner", H)
_define(user, "AddClipboardFormatListener", wintypes.BOOL, H)
_define(user, "GetWindowThreadProcessId", wintypes.DWORD, H, P)
_define(user, "FindWindowExW", H, H, H, wintypes.LPCWSTR, wintypes.LPCWSTR)
_define(user, "SendMessageTimeoutW", P, H, U, wintypes.WPARAM, wintypes.LPARAM, U, U, P)
_define(user, "DefWindowProcW", ctypes.c_ssize_t, H, U, wintypes.WPARAM, wintypes.LPARAM)
_define(user, "CreateWindowExW", H, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        *[ctypes.c_int] * 4, H, P, P, P)
_define(user, "SetTimer", P, H, P, U, P)
_define(user, "KillTimer", wintypes.BOOL, H, P)
_define(user, "RegisterHotKey", wintypes.BOOL, H, ctypes.c_int, U, U)
_define(user, "UnregisterHotKey", wintypes.BOOL, H, ctypes.c_int)
_define(user, "GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
_define(user, "RegisterRawInputDevices", wintypes.BOOL, P, U, U)
_define(user, "GetRawInputData", U, P, U, P, P, U)
_define(user, "GetClipboardSequenceNumber", wintypes.DWORD)
_define(user, "PostMessageW", wintypes.BOOL, H, U, wintypes.WPARAM, wintypes.LPARAM)
_define(user, "GetMessageW", ctypes.c_int, P, H, U, U)
_define(user, "PeekMessageW", wintypes.BOOL, P, H, U, U, U)
_define(user, "DispatchMessageW", ctypes.c_ssize_t, P)
_define(kernel, "GlobalAlloc", P, U, ctypes.c_size_t)
_define(kernel, "GlobalLock", P, P)
_define(kernel, "GlobalUnlock", wintypes.BOOL, P)
_define(kernel, "GlobalFree", P, P)
_define(kernel, "GlobalSize", ctypes.c_size_t, P)
_define(kernel, "OpenProcess", wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_define(kernel, "CloseHandle", wintypes.BOOL, wintypes.HANDLE)
_define(kernel, "QueryFullProcessImageNameW", wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, P)
_define(kernel, "GetModuleHandleW", P, wintypes.LPCWSTR)


class _Data(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_size_t), ("size", wintypes.DWORD), ("at", P)]


class _Device(ctypes.Structure):
    _fields_ = [("page", wintypes.USHORT), ("usage", wintypes.USHORT), ("flags", wintypes.DWORD), ("window", H)]


class _Key(ctypes.Structure):
    _fields_ = [("kind", wintypes.DWORD), ("size", wintypes.DWORD), ("device", P), ("w", P),
                ("scan", wintypes.USHORT), ("up", wintypes.USHORT), ("space", wintypes.USHORT), ("key", wintypes.USHORT),
                ("message", U), ("extra", wintypes.ULONG)]


# ---------------------------------------------------------------- コピーした中身

@contextlib.contextmanager
def _clipboard(window):
    """ほかのソフトが使用中なら、少し待ってやり直す（約 1 秒まで）。

    待っている間も、届いた知らせには返事をする。しないと、使用中のソフトとお互いに待ち合って、相手まで止めてしまう。
    """
    message, end = wintypes.MSG(), time.monotonic() + 1
    while not user.OpenClipboard(window):
        if time.monotonic() > end:
            raise OSError("使用中")
        user.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # 取り出さずに、返事だけをする
        time.sleep(0.01)
    try:
        yield
    finally:
        user.CloseClipboard()


def _read():
    data = user.GetClipboardData(TEXT)
    at = data and kernel.GlobalLock(data)
    if not at:
        return None
    try:
        raw = ctypes.string_at(at, kernel.GlobalSize(data))
    finally:
        kernel.GlobalUnlock(data)
    return raw.decode("utf-16-le", "surrogatepass").split("\0", 1)[0]


def _write(text):
    """先に置くものを用意し、できてから入れ替える。途中で失敗しても、元の中身を失わない。"""
    raw = (text + "\0").encode("utf-16-le", "surrogatepass")
    data = kernel.GlobalAlloc(2, len(raw))
    at = data and kernel.GlobalLock(data)
    if not at:
        raise OSError("用意できない")
    ctypes.memmove(at, raw, len(raw))
    kernel.GlobalUnlock(data)
    if not user.EmptyClipboard() or not user.SetClipboardData(TEXT, data):
        kernel.GlobalFree(data)
        raise OSError("置けない")


def _program(window):
    """window を出しているプログラムの名前。"""
    number = wintypes.DWORD()
    user.GetWindowThreadProcessId(window, ctypes.byref(number))
    process = number.value and kernel.OpenProcess(0x1000, False, number.value)
    if not process:
        return ""
    try:
        name, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        kernel.QueryFullProcessImageNameW(process, 0, name, ctypes.byref(size))
        return os.path.basename(name.value).lower()
    finally:
        kernel.CloseHandle(process)


def marked(paths):
    """フォルダかどうかを確かめて、path_core の印を付ける。中身は開かない。

    つながらない共有フォルダに待たされないよう、ドライブごとに別々に確かめ、LOOK 秒で切り上げる。
    """
    found, places = {}, {}
    for p in paths:
        places.setdefault(os.path.splitdrive(p)[0], {}).setdefault(os.path.dirname(p), []).append(p)

    def look(folders):
        for folder, inside in folders.items():
            with contextlib.suppress(OSError):
                if len(inside) > 50:  # 1 つずつ聞くより、フォルダごと聞くほうが速い
                    with os.scandir(folder) as entries:
                        kinds = {e.name: e.is_dir() for e in entries}
                    found.update((p, kinds[os.path.basename(p)]) for p in inside if os.path.basename(p) in kinds)
                    continue
            for p in inside:
                with contextlib.suppress(OSError, ValueError):
                    found[p] = stat.S_ISDIR(os.stat(p).st_mode)

    end = time.monotonic() + LOOK
    threads = [threading.Thread(target=look, args=(folders,), daemon=True) for folders in places.values()]
    for t in threads:
        t.start()
    for t in threads:
        t.join(max(0, end - time.monotonic()))
    ends = {True: "\\", False: "", None: path_core.UNKNOWN}
    return [p if p.endswith("\\") else p + ends[found.get(p)] for p in paths]


def held():
    """C のキーを押しているか。"""
    return user.GetAsyncKeyState(KEY_C) < 0


def _hear_keys(window):
    """キーが押されたら、window に知らせてもらう。横取りはしないので、ほかのソフトの動きは変わらない。"""
    return user.RegisterRawInputDevices(ctypes.byref(_Device(1, 6, 0x100, window)), 1, ctypes.sizeof(_Device))


def _c_key(l):
    """届いた知らせが C のキーなら、押したとき True、離したとき False。ほかのキーは見ずに None。"""
    key, size = _Key(), U(ctypes.sizeof(_Key))
    if user.GetRawInputData(l, 0x10000003, ctypes.byref(key), ctypes.byref(size), 24) != ctypes.sizeof(_Key) or key.key != KEY_C:
        return None
    return not key.up & 1


def _only_ctrl_shift():
    return all(user.GetAsyncKeyState(k) < 0 for k in WITH) and not any(user.GetAsyncKeyState(k) < 0 for k in WITHOUT)


# ---------------------------------------------------------------- 裏で動くプログラム

class Watcher:
    """コピーされるたびに中身を整え、長押しなら前のパスに足す。"""

    def __init__(self, window, collector, tell):
        self.window, self.collector, self.tell = window, collector, tell
        self.listening = False
        self.placed = []  # 今コピーしているもの。まだわからないときは空
        self.down = False  # C のキーを押したままか。押し続けている間の繰り返しを数えない
        self.asking = None  # 開いているフォルダを聞いているスレッド

    def _place(self, paths):
        _write(path_core.arrange(paths))
        self.placed = paths

    def copied(self):
        try:
            with _clipboard(self.window):
                owner = user.GetClipboardOwner()
                if owner == self.window:  # 自分が置いたもの
                    return
                self.placed = OTHER if user.CountClipboardFormats() else []
                text = _read() if owner and _program(owner) == PROGRAM else None
                new = self.collector.copied(text, held(), time.monotonic())
                if new is not None:
                    self._place(new)
        except OSError:  # 差し替えられなければ、Windows の元の形のまま貼れる
            self.collector.copied(None, False, 0)
            self.placed = OTHER
        self._listen(self.collector.pressing)

    def key(self, down):
        """C のキーが動いたときに呼ぶ。エクスプローラーで Ctrl+Shift+C を押していたら、開いているフォルダを聞き始める。

        何も選んでいないと、エクスプローラーは何もコピーしないので、キーで気づく。
        聞く間も窓が返事をできるように、別のスレッドで聞く。待ち合うと、エクスプローラーまで止めてしまう。
        """
        if down is None:
            return
        first, self.down = down and not self.down, down
        if not first or self.asking and self.asking.is_alive() or not _only_ctrl_shift():
            return
        window = path_folder.in_front()
        if window:
            self.asking = threading.Thread(target=self._ask_folder, daemon=True,
                                           args=(window, user.GetClipboardSequenceNumber(), time.monotonic()))
            self.asking.start()

    def _ask_folder(self, window, number, since):
        path = path_folder.opened(window)
        if path:
            self.found = path, number, since
            user.PostMessageW(self.window, WM_FOLDER, 0, 0)

    def folder(self):
        """何も選んでいなくて、開いているフォルダがわかったときに呼ぶ。選んでコピーしたときと同じに扱う。"""
        path, number, since = self.found
        try:
            with _clipboard(self.window):
                if user.GetClipboardSequenceNumber() != number:  # 聞いている間に、ほかのものがコピーされた
                    return
                new = self.collector.copied(f'"{path}"', held(), since)
                if new is not None:
                    self._place(new)
        except OSError:  # 置けなければ、元のコピーを残す
            self.collector.copied(None, False, 0)
        self._listen(self.collector.pressing)

    def check(self):
        kept = self.collector.check(held(), time.monotonic())
        if kept is not None:
            try:
                with _clipboard(self.window):
                    if user.GetClipboardOwner() != self.window:  # 新しくコピーされている。その知らせを先に受け取る
                        return
                    if kept:  # 空になったときは、今選んだものを置いたままにする
                        self._place(kept)
            except OSError:  # 次の機会にやり直す
                return
            self.tell(self.collector.keep(kept))
        self._listen(self.collector.pressing)

    def asked(self, kind, text):
        """画面からの頼みごと。できたら True。外したり並べ替えたりしたら、その形をすぐ貼れるように置き直す。"""
        kept = self.collector.kept
        if kind == CLEAR:
            self.collector.kept = []
            return True
        if not kept or kind not in (REMOVE, COPY, ORDER):
            return False
        if kind == REMOVE:
            kept = path_core.without(kept, [text])
        elif kind == ORDER:
            kept = path_core.ordered(kept, text.split("\n"))
        if kept:  # 空になったときは、今コピーされているものを残す
            try:
                with _clipboard(self.window):
                    self._place(kept)
            except OSError:
                return False
        self.collector.kept = kept
        return True

    def answer(self, window, message, w, l, name="kept"):
        """まとめたもの（kept）か、今コピーしているもの（placed）を渡す窓に届いた知らせ。

        中身はファイルに書かず、窓の文字として渡す（1 行に 1 つ）。
        """
        if message in (WM_GETTEXT, WM_GETTEXTLENGTH):
            raw = "\n".join(self.placed if name == "placed" else self.collector.kept).encode("utf-16-le", "surrogatepass")
            if message == WM_GETTEXTLENGTH:
                return len(raw) // 2
            if not w:
                return 0
            raw = raw[:(w - 1) * 2]
            ctypes.memmove(l, raw + b"\0\0", len(raw) + 2)
            return len(raw) // 2
        if message == WM_COPYDATA:
            data = _Data.from_address(l)
            text = ctypes.string_at(data.at, data.size).decode("utf-16-le", "surrogatepass") if data.size else ""
            return int(self.asked(data.kind, text))
        return user.DefWindowProcW(window, message, w, l)

    def _listen(self, on):
        """押している間だけ、離すのを待つ。

        その間は Ctrl+Shift+C を引き受け、エクスプローラーが何度もコピーし直して、コピーの履歴を埋めるのを防ぐ。
        """
        if on == self.listening:  # 始め直すと、確かめるのが後回しになり続ける
            return
        self.listening = on
        if on:
            user.RegisterHotKey(self.window, 1, CTRL_SHIFT, KEY_C)
            user.SetTimer(self.window, 1, 30, None)
        else:
            user.KillTimer(self.window, 1)
            user.UnregisterHotKey(self.window, 1)


def watch():
    """stop() が呼ばれるまで戻らない。もう動いていれば、すぐ戻る。"""
    kernel.CreateMutexW(None, False, NAME)
    if ctypes.get_last_error() == 183:
        return
    use_real_pixels()

    def receive(window, message, w, l):
        if message == WM_CLIPBOARDUPDATE:
            watcher.copied()
            return 0
        if message == WM_TIMER:
            watcher.check()
            return 0
        if message == WM_INPUT:
            watcher.key(_c_key(l))
        if message == WM_FOLDER:
            watcher.folder()
            return 0
        if message == WM_DESTROY:
            user.PostQuitMessage(0)
            return 0
        return user.DefWindowProcW(window, message, w, l)

    proc, module = PROC(receive), kernel.GetModuleHandleW(None)
    user.RegisterClassW(ctypes.byref(WindowClass(proc=proc, module=module, name=NAME)))
    window = user.CreateWindowExW(0, NAME, VERSION, 0, 0, 0, 0, 0, MESSAGE_ONLY, None, module, None)
    collector = path_core.Collector()
    collector.mark = marked
    watcher = Watcher(window, collector, Tip(NAME + "-Tip", module).show)
    answers = [("-List", PROC(watcher.answer)), ("-Now", PROC(lambda *args: watcher.answer(*args, name="placed")))]
    for name, answer in answers:
        user.RegisterClassW(ctypes.byref(WindowClass(proc=answer, module=module, name=NAME + name)))
        user.CreateWindowExW(0, NAME + name, "", 0, 0, 0, 0, 0, MESSAGE_ONLY, None, module, None)
    if not window or not user.AddClipboardFormatListener(window) or not _hear_keys(window):
        raise ctypes.WinError(ctypes.get_last_error())
    message = wintypes.MSG()
    while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        user.DispatchMessageW(ctypes.byref(message))


def _window(version=None):
    return user.FindWindowExW(MESSAGE_ONLY, None, NAME, version)


def running():
    """今の版が動いているか。"""
    return bool(_window(VERSION))


def start(python):
    """裏で動かし始める。猫の手を閉じても動き続ける。"""
    return subprocess.Popen([python, WATCH], cwd=os.path.expanduser("~"), close_fds=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


def stop():
    """どの版でも止める。止まるまで待つ（2 秒まで）。"""
    if window := _window():
        user.SendMessageTimeoutW(window, WM_CLOSE, 0, 0, 2, 2000, None)


def stop_old():
    """前の版が動いていたら止める。"""
    if _window() and not running():
        stop()


def _send(message, w, l, wait=2000, name="-List"):
    """中身を渡す窓に送り、返事を返す。返事がなければ None。"""
    window, result = user.FindWindowExW(MESSAGE_ONLY, None, NAME + name, None), ctypes.c_size_t()
    if not window or not user.SendMessageTimeoutW(window, message, w, l, 2, wait, ctypes.byref(result)):
        return None
    return result.value


def kept():
    """まとめたものの一覧。裏のプログラムから返事がなければ None。"""
    return _receive("-List")


def placed():
    """今コピーしているものの一覧。ここで整えたものでなければ OTHER、まだわからなければ空。返事がなければ None。"""
    return _receive("-Now")


def _receive(name):
    size = _send(WM_GETTEXTLENGTH, 0, 0, 300, name)  # 画面が何度も聞くので、長くは待たない
    if not size:
        return None if size is None else []
    text = ctypes.create_unicode_buffer(size + 1)
    if _send(WM_GETTEXT, size + 1, ctypes.addressof(text), 300, name) != size:  # 聞いている間に変わった。次に聞き直す
        return None
    return text.value.split("\n")


def ask(kind, text=""):
    """裏のプログラムに頼む。text は、外すパスか、並べ替えたあとの一覧（1 行に 1 つ）。できたら True。"""
    raw = text.encode("utf-16-le", "surrogatepass")
    data = ctypes.create_string_buffer(raw, len(raw) + 1)
    message = _Data(kind, len(raw), ctypes.addressof(data))
    return _send(WM_COPYDATA, 0, ctypes.addressof(message)) == 1


# ---------------------------------------------------------------- サインインしたときに始める登録

def _value(root, key, name):
    try:
        with winreg.OpenKey(root, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def registered():
    return _value(winreg.HKEY_CURRENT_USER, RUN, NAME) is not None


def register(python):
    """登録する。フォルダを移したあとに呼ぶと、新しい場所に直す。"""
    command = subprocess.list2cmdline([python, WATCH])
    if _value(winreg.HKEY_CURRENT_USER, RUN, NAME) != command:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, command)


def unregister():
    with contextlib.suppress(FileNotFoundError):
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, NAME)


def blocked():
    """登録してあっても、Windows の設定で始まらないようになっているか。"""
    mark = _value(winreg.HKEY_CURRENT_USER, APPROVED, NAME)  # タスク マネージャーで無効にすると、先頭が奇数になる
    return bool(isinstance(mark, bytes) and mark and mark[0] & 1
                or any(_value(root, POLICY, "DisableCurrentUserRun") == 1
                       for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)))
