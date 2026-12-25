"""python -m unittest で実行する。普段使っているものには触れない（名前を分ける）。コピーした中身も変えない。"""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ["NEKONOTE_HOME"] = f"test-{os.getpid()}"  # path_windows を読み込む前に決める
import neko_look as look
import path_core as core
import path_tip as tip
import path_windows as windows


def wait(check):
    for _ in range(100):
        if check():
            return True
        time.sleep(0.05)
    return False


class Test(unittest.TestCase):
    def setUp(self):
        self.addCleanup(windows.stop)
        self.addCleanup(windows.unregister)

    def test_name(self):
        self.assertRegex(windows.NAME, "^NekonotePathCopy-")

    def test_start_and_stop(self):
        self.assertFalse(windows.running())
        windows.stop()  # 動いていなくても困らない
        first = windows.start(sys.executable)
        self.assertTrue(wait(windows.running))
        second = subprocess.run([sys.executable, windows.WATCH], timeout=10)  # 2 つ目は、すぐ終わる
        self.assertEqual(second.returncode, 0)
        self.assertTrue(windows.running())
        windows.stop()
        self.assertTrue(wait(lambda: not windows.running()))
        self.assertEqual(first.wait(10), 0)

    def test_replace_old(self):
        """前の版が動いていたら、入れ替えられること。今の版は止めないこと。"""
        first = windows.start(sys.executable)
        self.assertTrue(wait(windows.running))
        windows.stop_old()
        self.assertTrue(windows.running())
        with mock.patch.object(windows, "VERSION", "new"):
            self.assertFalse(windows.running())
            windows.stop_old()
        self.assertFalse(windows.running())
        self.assertEqual(first.wait(10), 0)

    def test_register(self):
        self.assertFalse(windows.registered())
        windows.register(r"C:\仮\python w.exe")
        self.assertTrue(windows.registered())
        value = windows._value(windows.winreg.HKEY_CURRENT_USER, windows.RUN, windows.NAME)
        self.assertTrue(value.startswith(r'"C:\仮\python w.exe" '), value)
        self.assertIn(windows.WATCH, value)
        windows.unregister()
        windows.unregister()
        self.assertFalse(windows.registered())

    def test_blocked(self):
        for mark, policy, answer in ((None, None, False), (b"\x02\0", None, False), (b"\x03\0", None, True), (None, 1, True)):
            with mock.patch.object(windows, "_value", lambda root, key, name: mark if key == windows.APPROVED else policy):
                self.assertEqual(windows.blocked(), answer)

    def copy(self, owner, text, program="explorer.exe", busy=False):
        """本物のコピーの中身には触れずに、差し替えの判断だけを確かめる。"""
        clipboard = mock.MagicMock(side_effect=OSError if busy else None)
        with mock.patch.multiple(windows, _clipboard=clipboard, _program=lambda w: program, _read=lambda: text, held=lambda: False,
                                 _write=mock.DEFAULT) as fake, mock.patch.multiple(
                                     windows.user, GetClipboardOwner=lambda: owner, CountClipboardFormats=lambda: 1):
            self.watcher.copied()
            return [c.args[0] for c in fake["_write"].call_args_list]

    def test_copied(self):
        self.watcher = windows.Watcher(1, core.Collector(), None)
        self.watcher._listen = lambda on: None
        path = '"C:\\a.txt"'
        self.assertEqual(self.copy(2, path), ["C:\\\r\n・a.txt"])
        self.assertEqual(self.watcher.placed, ["C:\\a.txt"])
        self.assertEqual(self.copy(1, "C:\\a.txt"), [])  # 自分が置いたものでは、区切らない
        self.assertEqual(self.watcher.placed, ["C:\\a.txt"])
        self.assertEqual(self.copy(2, path, program="other.exe"), [])
        self.assertEqual(self.watcher.placed, windows.OTHER)  # 中身は伝えない
        self.assertEqual(self.copy(2, path, busy=True), [])

    def press(self, *downs, front=5, path="C:\\仮", keys=True, others=False, busy=False):
        """C のキーを動かし、コピーに置いた文字を返す。others は、聞いている間にほかのものがコピーされたか。"""
        numbers = iter([1, 2 if others else 1])
        clipboard = mock.MagicMock(side_effect=OSError if busy else None)
        with (mock.patch.multiple(windows, _clipboard=clipboard, held=lambda: False, _only_ctrl_shift=lambda: keys, _write=mock.DEFAULT) as fake,
              mock.patch.multiple(windows.path_folder, in_front=lambda: front, opened=lambda w: path),
              mock.patch.multiple(windows.user, GetClipboardSequenceNumber=lambda: next(numbers), PostMessageW=mock.DEFAULT) as sent):
            for down in downs:
                self.watcher.key(down)
                if self.watcher.asking:
                    self.watcher.asking.join(5)
            for _ in sent["PostMessageW"].call_args_list:
                self.watcher.folder()
            return [c.args[0] for c in fake["_write"].call_args_list]

    def test_folder(self):
        """何も選んでいないとき、開いているフォルダを置くこと。それ以外では、コピーの中身を変えないこと。"""
        self.watcher = windows.Watcher(1, core.Collector(), None)
        self.watcher.collector.mark = lambda paths: [p + "\\" for p in paths]
        self.watcher._listen = lambda on: None
        self.assertEqual(self.press(None, True, True, True, False), ["C:\\仮\\"])  # 押し続けても 1 回
        self.assertEqual(self.watcher.placed, ["C:\\仮\\"])
        self.assertEqual(self.press(True, False, path=None), [])  # 選んでいる、パスがない
        self.assertEqual(self.press(True, False, front=None), [])  # ほかのソフト、文字の入力中
        self.assertEqual(self.press(True, False, keys=False), [])
        self.assertEqual(self.press(True, False, others=True), [])
        self.assertEqual(self.press(True, False, busy=True), [])

    def test_folder_hold(self):
        """長押しすると、まとめたものに足し、もう一度で外すこと。"""
        collector = core.Collector()
        collector.mark = lambda paths: [p + "\\" for p in paths]
        for kept in (["C:\\仮\\"], []):
            collector.copied('"C:\\仮"', True, 0)
            found = collector.check(True, core.HOLD)
            self.assertEqual(found, kept)
            collector.keep(found)
            collector.check(False, 1)

    def test_in_front(self):
        """エクスプローラーの一覧を使っているときだけ、働くこと。"""
        folder = windows.path_folder
        for front, focus, answer in ((folder.EXPLORER, "DirectUIHWND", 1), (folder.EXPLORER, "Edit", None),
                                     ("Progman", "SysListView32", None), ("Other", "DirectUIHWND", None)):
            def look(thread, info):
                info._obj.focus = 2
                return 1

            with (mock.patch.object(folder, "_class", {1: front, 2: focus}.get),
                  mock.patch.multiple(folder.user, GetForegroundWindow=lambda: 1, GetWindowThreadProcessId=lambda w, p: 0, GetGUIThreadInfo=look)):
                self.assertEqual(folder.in_front(), answer)

    def test_asked(self):
        a, b, c = "C:\\仮\\a.txt", "C:\\仮\\b.txt", "C:\\仮\\c.txt"
        watcher = windows.Watcher(1, core.Collector(), None)

        def ask(kind, text="", busy=False):
            """(できたか, コピーに置いた文字, まとめたもの)"""
            with mock.patch.multiple(windows, _clipboard=mock.MagicMock(side_effect=OSError if busy else None), _write=mock.DEFAULT) as fake:
                done = watcher.asked(kind, text)
            return done, [x.args[0] for x in fake["_write"].call_args_list], watcher.collector.kept

        self.assertEqual(ask(windows.COPY), (False, [], []))  # 空のときは、コピーの中身を変えない
        watcher.collector.kept = [a, b, c]
        self.assertEqual(ask(windows.COPY), (True, [core.arrange([a, b, c])], [a, b, c]))
        self.assertEqual(ask(windows.ORDER, "\n".join([c, a, b])), (True, [core.arrange([c, a, b])], [c, a, b]))
        self.assertEqual(ask(windows.REMOVE, a), (True, [core.arrange([c, b])], [c, b]))
        self.assertEqual(ask(windows.ORDER, "\n".join([b, c]), busy=True), (False, [], [c, b]))  # 置けなければ、並びも変えない
        self.assertEqual(ask(windows.REMOVE, c), (True, [core.arrange([b])], [b]))
        self.assertEqual(ask(windows.REMOVE, b), (True, [], []))
        watcher.collector.kept = [a]
        self.assertEqual(ask(windows.CLEAR), (True, [], []))
        self.assertEqual(ask(9), (False, [], []))

    def test_marked(self):
        with tempfile.TemporaryDirectory() as top:
            os.mkdir(os.path.join(top, "フォルダ.txt"))
            open(os.path.join(top, "拡張子なし"), "w").close()
            paths = [os.path.join(top, n) for n in ("フォルダ.txt", "拡張子なし", "ない")] + ["C:\\"]
            answer = [paths[0] + "\\", paths[1], paths[2] + "?", "C:\\"]
            self.assertEqual(windows.marked(paths), answer)
            many = [os.path.join(top, f"{n}.txt") for n in range(60)]  # 多いときは、別の方法で確かめる
            for p in many[1:]:
                open(p, "w").close()
            self.assertEqual(windows.marked(paths + many), answer + [many[0] + "?"] + many[1:])

    def test_marked_slow(self):
        """返事のないドライブがあっても待ち続けず、ほかのドライブの結果は使うこと。"""
        end, real = threading.Event(), os.stat
        self.addCleanup(end.set)
        def slow(path):
            if path.startswith("Q:"):
                end.wait(5)
                raise OSError
            return real(path)

        with mock.patch.object(windows.os, "stat", slow):
            before = time.monotonic()
            self.assertEqual(windows.marked(["Q:\\a", os.environ["SystemRoot"]]), ["Q:\\a?", os.environ["SystemRoot"] + "\\"])
            self.assertLess(time.monotonic() - before, 1)

    def test_talk(self):
        """別のプログラムとして動かし、まとめたものを受け取れること。とても多くても、欠けないこと。"""
        self.assertIsNone(windows.kept())
        self.assertFalse(windows.ask(windows.CLEAR))
        code = ("import contextlib, path_core, path_windows as w\n"
                "w._write, w._clipboard = lambda text: None, lambda window: contextlib.nullcontext()\n"  # コピーした中身を変えない
                "make = path_core.Collector.__init__\n"
                "def start(self):\n    make(self)\n    self.kept = [f'C:\\\\仮\\\\{n}😀' + 'あ' * 200 for n in range(3000)]\n"
                "path_core.Collector.__init__ = start\nw.watch()")
        process = subprocess.Popen([sys.executable, "-c", code], cwd=os.path.dirname(windows.WATCH))
        self.assertTrue(wait(windows.kept))
        paths = [f"C:\\仮\\{n}😀" + "あ" * 200 for n in range(3000)]
        self.assertEqual(windows.kept(), paths)
        self.assertTrue(windows.ask(windows.REMOVE, paths[1]))
        self.assertEqual(windows.kept(), paths[:1] + paths[2:])
        self.assertTrue(windows.ask(windows.ORDER, "\n".join(reversed(paths))))
        self.assertEqual(windows.kept(), (paths[:1] + paths[2:])[::-1])
        self.assertEqual(windows.placed(), windows.kept())
        self.assertTrue(windows.ask(windows.CLEAR))
        self.assertEqual(windows.kept(), [])
        windows.stop()
        self.assertEqual(process.wait(10), 0)

    def test_listen_once(self):
        """何度もコピーされても、離すのを待つ時計を始め直さないこと。"""
        watcher = windows.Watcher(1, core.Collector(), None)
        with mock.patch.object(windows, "user") as user:
            for on in (False, True, True, False, False):
                watcher._listen(on)
        self.assertEqual((user.SetTimer.call_count, user.KillTimer.call_count, user.UnregisterHotKey.call_count), (1, 1, 1))

    def test_tip_place(self):
        area = (0, 0, 1000, 800)
        self.assertEqual(tip.place((100, 100), (200, 40), area, 16), (116, 116))
        self.assertEqual(tip.place((990, 790), (200, 40), area, 16), (774, 734))

    def test_tip_color(self):
        self.assertEqual((tip.BACK, tip.TEXT), (look.EDGE, look.TEXT))


if __name__ == "__main__":
    unittest.main()
