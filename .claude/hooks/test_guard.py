"""python -m unittest discover -s .claude/hooks で実行する。"""
import json
import os
import subprocess
import sys
import unittest

GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard.py")
sys.path.insert(0, os.path.dirname(GUARD))
from guard import reason  # noqa: E402

STOP = [
    r"cat C:\Users\user\猫の手\ear_builder\settings.json",
    "cat /c/Users/user/猫の手/ear_builder/settings.json",
    'ls "$HOME/猫の手"',
    'ls "$HOME"/猫の手',
    "rm -r ~/猫の手",
    r"Get-Content $env:USERPROFILE\猫の手\ear_builder\settings.json",
    "cd ~ && cat 猫の手/ear_builder/settings.json",
    "Join-Path $HOME '猫の手'",
    """python -c "import os; os.listdir(os.path.join(os.path.expanduser('~'), '猫の手'))" """,
    r"""python -c "open('C:\\Users\\user\\猫の手\\ear_builder\\settings.json')" """,
    "gh repo edit owner/nekonote --visibility public --accept-visibility-change-consequences",
    "gh repo edit --visibility=public",
    "gh repo create x --public",
    "gh api -X PATCH repos/owner/nekonote -F private=false",
]
PASS = [
    "git commit -m '猫の手を直す'",
    "git commit -m '猫の手の設定画面を直す' && git push",
    "grep -n 猫の手 README.md",
    r"cat C:\Users\user\work\nekonote\README.md",
    "python -m unittest discover -s tools/ear_builder",
    "gh repo view --json visibility",
    "gh repo create x --private",
    "git log --oneline",
]


class Test(unittest.TestCase):
    def test_stop(self):
        for command in STOP:
            with self.subTest(command):
                self.assertTrue(reason("Bash", {"command": command}))

    def test_pass(self):
        for command in PASS:
            with self.subTest(command):
                self.assertIsNone(reason("Bash", {"command": command}))

    def test_files(self):
        inside = r"C:\Users\user\猫の手\ear_builder\settings.json"
        self.assertTrue(reason("Read", {"file_path": inside}))
        self.assertTrue(reason("Grep", {"pattern": "x", "path": r"C:\Users\user\猫の手"}))
        self.assertIsNone(reason("Write", {"file_path": r"C:\a\README.md", "content": inside}))

    def test_exit_code(self):
        for command, code in ((STOP[0], 2), (PASS[0], 0)):
            call = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}, ensure_ascii=False)
            done = subprocess.run([sys.executable, "-I", GUARD], input=call.encode("utf-8"), capture_output=True, timeout=20)
            self.assertEqual(done.returncode, code)
            self.assertEqual(bool(done.stderr.decode("utf-8")), code == 2)


if __name__ == "__main__":
    unittest.main()
