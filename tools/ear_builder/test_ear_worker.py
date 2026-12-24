"""python -m unittest で実行する。"""
import copy
import os
import tempfile
import time
import unittest

import ear_core as core
import ear_worker
import make_sample


class SlowJobs(ear_worker.Jobs):
    """終わらない処理と、途中で落ちる処理のまね。"""

    def hang(self, folder):
        open(os.path.join(folder, core.tmp_prefix(os.getpid()) + "x.tmp"), "w").close()
        self.step("始めた")
        while True:
            time.sleep(1)

    def crash(self):
        os._exit(1)

    def echo(self, x):
        return x


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.keep = os.path.join(self.dir, "控え")
        self.settings = core.default_settings()
        self.settings["places"] = copy.deepcopy(make_sample.PLACES)
        self.settings["base_ear"] = os.path.join(self.dir, "base.ear")
        with open(self.settings["base_ear"], "wb") as f:
            f.write(make_sample.build())
        files = core.config_files(make_sample.build())
        self.places = self.settings["places"]
        self.settings["rules"] = core.candidates(files, self.places[0], self.settings)
        self.jobs = [("検証", "メイン", b) for b in self.places[:3]]
        for env, site, b in self.jobs:
            core.set_folder(self.settings, b, env, site, os.path.join(self.dir, "out", b["name"]))


class JobsTest(Base):
    def test_load(self):
        jobs = ear_worker.Jobs()
        first = jobs.load(self.settings)
        self.assertEqual(first["files"], core.config_files(make_sample.build()))
        self.assertEqual(first["place"], "拠点A")
        self.assertIsNone(jobs.load(self.settings, first["stamp"])["files"])
        for path, code in (("", "E70"), (self.dir + "/none.ear", "E61")):
            with self.assertRaises(core.ToolError) as cm:
                jobs.load({**self.settings, "base_ear": path})
            self.assertEqual(cm.exception.code, code)

    def test_preview_matches_core(self):
        files = core.config_files(make_sample.build())
        for env, site, b, diff, notes, error in ear_worker.Jobs().preview(self.settings, self.jobs):
            try:
                _, want, said = core.plan(files, self.settings, b, env, site)
            except core.ToolError as e:
                self.assertEqual(error, str(e))
                continue
            self.assertEqual(([d[:5] for d in diff], notes, error), ([tuple(d) for d in want], said, ""))

    def test_create(self):
        steps = []
        jobs = ear_worker.Jobs(steps.append)
        self.assertEqual(jobs.existing(self.settings, self.jobs), [])
        ok, changed, same = jobs.create(self.settings, self.jobs, self.keep)
        self.assertEqual((changed, same), (0, 0))
        self.assertEqual((len(steps), sum(s[0] for s in steps)), (3, ok))
        self.assertGreater(ok, 0)
        self.assertEqual(len(jobs.existing(self.settings, self.jobs)), ok)
        env, site, b = self.jobs[0]
        made = core.output_path(self.settings, b, env, site)
        self.assertEqual(core.compare(core.read_bytes(self.settings["base_ear"]), core.read_bytes(made)), [])

    def test_own_output(self):
        jobs, own = ear_worker.Jobs(lambda body: None), os.path.join(self.dir, "別")
        env, site, b = self.jobs[1]
        core.set_folder(self.settings, b, env, site, own)
        self.assertEqual(jobs.create(self.settings, self.jobs[1:2], self.keep), (1, 0, 0))
        self.assertEqual(os.listdir(own), ["base.ear"])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "out")))
        self.assertEqual(jobs.existing(self.settings, self.jobs), ["検証・メイン・拠点B"])
        env, site, b = self.jobs[0]
        core.set_folder(self.settings, b, env, site, own)
        with self.assertRaises(core.ToolError) as cm:
            jobs.existing(self.settings, self.jobs)
        self.assertEqual(cm.exception.code, "E82")

    def test_detect(self):
        empty = {**self.settings, "rules": []}
        name, found = ear_worker.Jobs().detect(empty)
        self.assertEqual((name, found), ("拠点A", self.settings["rules"]))
        self.assertEqual(ear_worker.Jobs().detect(empty, "")[1], [])


class EngineTest(Base):
    def setUp(self):
        super().setUp()
        self.engine = ear_worker.Engine(SlowJobs)
        self.addCleanup(self.engine.stop, 10)

    def get(self):
        while True:
            turn, kind, body = self.engine.events.get(timeout=30)
            if turn == self.engine.turn:
                return kind, body

    def test_results_and_errors(self):
        self.engine.start("echo", ("値",))
        self.assertEqual(self.get(), ("done", "値"))
        pid = self.engine.process.pid
        self.engine.start("load", ({**self.settings, "base_ear": ""},))
        kind, (code, text) = self.get()
        self.assertEqual((kind, code, text[:5]), ("error", "E70", "[E70]"))
        self.engine.start("none")
        self.assertEqual(self.get()[1][0], "E99")
        self.engine.start("create", (copy.deepcopy(self.settings), self.jobs, self.keep))
        self.assertEqual([self.get()[0] for _ in range(4)], ["step", "step", "step", "done"])
        self.assertEqual(self.engine.process.pid, pid)

    def test_stop_and_start_again(self):
        """終わらない処理を止めると、書きかけのファイルだけが消え、次の処理ができること。"""
        other = os.path.join(self.dir, "nekonote-0-other.tmp")
        open(other, "w").close()
        self.engine.start("hang", (self.dir,), [self.dir])
        self.assertEqual(self.get()[0], "step")
        began = time.perf_counter()
        self.engine.stop()
        self.assertLess(time.perf_counter() - began, 1)
        self.engine.thread.join(10)
        self.assertEqual([n for n in os.listdir(self.dir) if n.endswith(".tmp")], [os.path.basename(other)])
        self.engine.start("echo", (1,))
        self.assertEqual(self.get(), ("done", 1))

    def test_stop_at_once(self):
        self.engine.start("hang", (self.dir,), [self.dir])
        self.engine.stop()
        self.engine.start("echo", (2,))
        self.assertEqual(self.get(), ("done", 2))

    def test_crash(self):
        self.engine.start("crash")
        self.assertEqual(self.get()[0], "lost")
        self.engine.start("echo", (3,))
        self.assertEqual(self.get(), ("done", 3))


if __name__ == "__main__":
    unittest.main()
