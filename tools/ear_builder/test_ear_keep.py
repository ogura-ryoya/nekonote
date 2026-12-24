"""python -m unittest で実行する。"""
import json
import os
import tempfile
import unittest
from unittest import mock

import ear_core as core
import ear_keep as keep
import ear_worker
from test_ear_worker import Base

WRITE = core.write_file


class KeepTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.folder = tmp.name, os.path.join(tmp.name, "控え")
        self.a, self.b, self.c = (os.path.join(self.dir, n, "x.ear") for n in "abc")

    def put(self, path, data):
        WRITE(path, data)

    def get(self, path):
        with open(path, "rb") as f:
            return f.read()

    def kept(self):
        return sorted(self.get(os.path.join(self.folder, n)) for n in os.listdir(self.folder) if n.endswith(".ear"))

    def run_all(self, **data):
        run = keep.Run(self.folder)
        for name, body in data.items():
            run.save("検証・" + name, getattr(self, name), body)
        return run

    def fail(self, code, fn, *args):
        with self.assertRaises(core.ToolError) as cm:
            fn(*args)
        self.assertEqual(cm.exception.code, code)
        return str(cm.exception)

    def no_tmp(self):
        self.assertEqual([n for _, _, names in os.walk(self.dir) for n in names if n.endswith(".tmp")], [])

    def test_one_backup_each(self):
        self.put(self.a, b"1")
        self.run_all(a=b"2", b=b"new")
        self.assertEqual((self.kept(), keep.read_book(self.folder)["added"]), ([b"1"], 1))
        self.run_all(a=b"2")  # 同じ内容なら、控えも記録も変わらない
        self.assertEqual((self.kept(), len(keep.read_book(self.folder)["items"])), ([b"1"], 1))
        self.run_all(a=b"3")
        self.assertEqual(self.kept(), [b"2"])

    def test_swap_and_back(self):
        self.put(self.a, b"a1")
        self.put(self.b, b"b1")
        self.run_all(a=b"a2", b=b"b2", c=b"c2")
        self.assertEqual(keep.swap(self.folder, ""), (2, 0))
        self.assertEqual([self.get(p) for p in (self.a, self.b, self.c)], [b"a1", b"b1", b"c2"])
        self.assertEqual(self.kept(), [b"a2", b"b2"])
        self.assertEqual(keep.swap(self.folder, ""), (2, 0))
        self.assertEqual([self.get(p) for p in (self.a, self.b)], [b"a2", b"b2"])
        self.assertEqual(self.kept(), [b"a1", b"b1"])

    def test_leave_changed_missing_and_base(self):
        for p in (self.a, self.b, self.c):
            self.put(p, b"1")
        self.run_all(a=b"2", b=b"2", c=b"2")
        self.put(self.a, b"other")
        os.remove(self.b)
        self.assertEqual(keep.look(self.folder, self.c)[1], [keep.CHANGED, keep.GONE, keep.BASE])
        self.assertEqual(keep.swap(self.folder, self.c), (0, 0))
        self.assertEqual((self.get(self.a), os.path.exists(self.b), self.get(self.c)), (b"other", False, b"2"))
        self.assertEqual(keep.read_book(self.folder)["now"], keep.NEW)

    def test_no_backup_no_overwrite(self):
        """控えや記録を残せなければ、上書きしない。前の回の控えも残す。"""
        self.put(self.a, b"1")
        self.run_all(a=b"2")
        book = keep.read_book(self.folder)
        for part in (".ear", keep.BOOK):
            def broken(path, data):
                if path.startswith(self.folder) and path.endswith(part):
                    raise OSError("容量不足")
                WRITE(path, data)
            with mock.patch.object(core, "write_file", broken):
                self.fail("E83", keep.Run(self.folder).save, "検証・a", self.a, b"3")
            self.assertEqual((self.get(self.a), self.kept(), keep.read_book(self.folder)), (b"2", [b"1"], book))
        self.no_tmp()

    def test_output_in_use(self):
        """出力先に書けないときは、出力先も、前の回の控えと記録も変わらない。"""
        self.put(self.a, b"1")
        self.run_all(a=b"2")
        book = keep.read_book(self.folder)
        real = os.replace

        def locked(tmp, path):
            if path == self.a:
                raise PermissionError
            real(tmp, path)

        with mock.patch.object(core.os, "replace", locked), mock.patch.object(core.time, "sleep"):
            self.fail("E67", keep.Run(self.folder).save, "検証・a", self.a, b"3")
            keep_state = keep.swap(self.folder, "")
        self.assertEqual(keep_state, (0, 1))
        self.assertEqual((self.get(self.a), self.kept(), keep.read_book(self.folder)), (b"2", [b"1"], book))
        self.no_tmp()

    def test_broken_write_goes_back(self):
        """書いたものが壊れていたら（E69）、前の EAR に自動で戻す。"""
        self.put(self.a, b"1")

        def broken(path, data):
            WRITE(path, b"broken" if path == self.a and data == b"2" else data)

        with mock.patch.object(core, "write_file", broken):
            self.assertIn("戻しました", self.fail("E69", keep.Run(self.folder).save, "検証・a", self.a, b"2"))
        self.assertEqual((self.get(self.a), self.kept(), keep.read_book(self.folder)), (b"1", [], None))

    def test_broken_and_cannot_go_back(self):
        """自動で戻せなければ、控えを残し、その場所を知らせる。"""
        self.put(self.a, b"1")
        with mock.patch.object(core, "write_file", lambda path, data: WRITE(path, b"broken" if path == self.a else data)):
            said = self.fail("E69", keep.Run(self.folder).save, "検証・a", self.a, b"2")
        self.assertIn(self.folder, said)
        self.assertEqual(self.kept(), [b"1"])

    def test_stopped_anywhere(self):
        """どの書き込みの直前で止まっても、前の EAR が出力先か控えに残る。入れ替えは、やり直せば終わる。"""
        class Stop(BaseException):
            pass

        def until(n):
            left = [n]

            def write(path, data):
                if not left[0]:
                    raise Stop
                left[0] -= 1
                WRITE(path, data)
            return mock.patch.object(core, "write_file", write)

        for n in range(3):
            self.put(self.a, b"%d" % n)
            with until(n), self.assertRaises(Stop):
                keep.Run(self.folder).save("検証・a", self.a, b"new")
            self.assertEqual(self.get(self.a), b"%d" % n)
        for n in range(5):
            self.put(self.a, b"a1")
            self.put(self.b, b"b1")
            self.run_all(a=b"a2", b=b"b2")
            with until(n), self.assertRaises(Stop):
                keep.swap(self.folder, "")
            for path, both in ((self.a, {b"a1", b"a2"}), (self.b, {b"b1", b"b2"})):
                self.assertLessEqual(both, {self.get(path), *self.kept()})
            self.assertEqual(keep.swap(self.folder, ""), (2, 0))
            self.assertEqual((self.get(self.a), self.get(self.b)), (b"a1", b"b1"))

    def test_damaged_backup_or_book(self):
        self.put(self.a, b"1")
        self.run_all(a=b"2")
        self.put(keep.kept_path(self.folder, keep.read_book(self.folder)["items"][0], keep.OLD), b"?")
        self.assertEqual(keep.swap(self.folder, ""), (0, 1))
        self.assertEqual(self.get(self.a), b"2")
        for text in ("{", json.dumps({"now": "new"}), "[]"):
            self.put(os.path.join(self.folder, keep.BOOK), text.encode())
            self.fail("E84", keep.read_book, self.folder)

    def test_name_for_file(self):
        self.put(self.a, b"1")
        keep.Run(self.folder).save('検証・A/B:"C"', self.a, b"2")
        self.assertEqual(self.kept(), [b"1"])


class WorkerTest(Base):
    def test_create_and_undo(self):
        """作り直しと入れ替えを、頼む側から通して確かめる。"""
        steps = []
        jobs = ear_worker.Jobs(steps.append)
        path = core.output_path(self.settings, self.places[1], "検証", "メイン")
        WRITE(path, b"old")
        self.assertEqual(jobs.create(self.settings, self.jobs[:2], self.keep), (2, 1, 0))
        made = core.read_bytes(path)
        self.assertIn(self.keep, steps[1][1])
        self.assertNotIn(self.keep, steps[0][1])
        self.assertNotIn("同じ内容", steps[0][1] + steps[1][1])
        self.assertEqual(jobs.create(self.settings, self.jobs[:2], self.keep), (2, 0, 2))  # 同じ設定で作り直しても、控えは変わらない
        self.assertIn("前と同じ内容でした", steps[2][1])
        book, states = jobs.undo_look(self.keep, self.settings["base_ear"])
        self.assertEqual((states, book["added"]), ([keep.READY], 1))
        self.assertEqual(jobs.undo(self.keep, self.settings["base_ear"]), (1, 0))
        self.assertEqual(core.read_bytes(path), b"old")
        self.assertEqual(jobs.undo(self.keep, self.settings["base_ear"]), (1, 0))
        self.assertEqual(core.read_bytes(path), made)


if __name__ == "__main__":
    unittest.main()
