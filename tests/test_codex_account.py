"""End-to-end tests: run the real script against a throwaway shared home, account homes and a fake `codex`."""

import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

SCRIPT = Path(__file__).resolve().parent.parent / "codex-account"

FAKE_CODEX = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import base64, json, os, sys, time
    home = os.environ["CODEX_HOME"]
    if sys.argv[1:2] == ["login"]:
        payload = base64.urlsafe_b64encode(json.dumps({"email": os.environ["FAKE_EMAIL"]}).encode()).decode()
        with open(os.path.join(home, "auth.json"), "w") as stream:
            json.dump({"tokens": {"id_token": "h." + payload.rstrip("=") + ".s"}}, stream)
        sys.exit(0)
    time.sleep(float(os.environ.get("FAKE_SLEEP", "0")))
    print(json.dumps({"home": os.path.basename(home), "args": sys.argv[1:]}))
    """
)


def login_file(email):
    payload = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode().rstrip("=")
    return json.dumps({"tokens": {"id_token": f"header.{payload}.signature"}})


class CodexAccountTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.shared = self.root / "shared"
        self.accounts = self.root / "data" / "codex-cli-accounts"
        (self.root / "config" / "codex-account").mkdir(parents=True)
        (self.root / "config" / "codex-account" / "config.toml").write_text(
            'default = "personal"\n[accounts]\npersonal = "me@personal.test"\nwork = "me@work.test"\n'
        )
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "codex").write_text(FAKE_CODEX)
        (bin_dir / "codex").chmod(0o755)
        self.env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            XDG_CONFIG_HOME=str(self.root / "config"),
            XDG_DATA_HOME=str(self.root / "data"),
            CODEX_SHARED_HOME=str(self.shared),
        )
        self.write(self.shared / "config.toml", "model = 'shared'")
        self.write(self.accounts / "personal" / "auth.json", login_file("me@personal.test"))
        self.write(self.accounts / "work" / "auth.json", login_file("me@work.test"))

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_tool(self, *args, answer="", **env):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            input=answer,
        )

    def ran(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_runs_the_named_account_in_its_own_home(self):
        result = self.ran(self.run_tool("work", "exec", "hello"))

        self.assertEqual(result["home"], "work")
        self.assertEqual(result["args"], ["-c", 'cli_auth_credentials_store="file"', "exec", "hello"])

    def test_runs_the_default_account_without_a_name(self):
        result = self.ran(self.run_tool("exec", "hello"))

        self.assertEqual(result["home"], "personal")

    def test_runs_two_accounts_at_the_same_time(self):
        started = time.monotonic()
        runs = [
            subprocess.Popen(
                [sys.executable, str(SCRIPT), name, "exec", "x"],
                env={**self.env, "FAKE_SLEEP": "1.5"},
                stdout=subprocess.PIPE,
                text=True,
            )
            for name in ("personal", "work")
        ]
        homes = sorted(json.loads(run.communicate()[0])["home"] for run in runs)

        self.assertEqual(homes, ["personal", "work"])
        self.assertLess(time.monotonic() - started, 2.9)

    def test_links_shared_entries_and_keeps_logins_private(self):
        self.run_tool("personal", "exec", "x")

        home = self.accounts / "personal"
        self.assertTrue((home / "config.toml").is_symlink())
        self.assertEqual((home / "config.toml").read_text(), "model = 'shared'")
        self.assertFalse((home / "auth.json").is_symlink())
        self.assertFalse((self.shared / "auth.json").exists())

    def test_merges_an_account_folder_into_the_shared_one_keeping_the_newer_file(self):
        self.write(self.shared / "sessions" / "a.jsonl", "old")
        old = time.time() - 60
        os.utime(self.shared / "sessions" / "a.jsonl", (old, old))
        self.write(self.accounts / "personal" / "sessions" / "a.jsonl", "new")
        self.write(self.accounts / "personal" / "sessions" / "b.jsonl", "only here")

        self.run_tool("personal", "exec", "x")

        self.assertEqual((self.shared / "sessions" / "a.jsonl").read_text(), "new")
        self.assertEqual((self.shared / "sessions" / "b.jsonl").read_text(), "only here")
        aside = list((self.accounts / ".set-aside").rglob("a.jsonl"))
        self.assertEqual([path.read_text() for path in aside], ["old"])

    def test_never_mixes_the_files_of_two_sqlite_databases(self):
        self.write(self.shared / "state.sqlite", "shared db")
        self.write(self.accounts / "personal" / "state.sqlite", "account db")
        self.write(self.accounts / "personal" / "state.sqlite-wal", "account wal")
        self.write(self.accounts / "personal" / "fresh.sqlite", "fresh db")
        self.write(self.accounts / "personal" / "fresh.sqlite-wal", "fresh wal")
        self.write(self.accounts / "personal" / ".sqlite-maintenance.lock", "")

        self.ran(self.run_tool("personal", "exec", "x"))

        self.assertEqual((self.shared / "state.sqlite").read_text(), "shared db")
        self.assertFalse((self.shared / "state.sqlite-wal").exists())
        self.assertEqual((self.shared / "fresh.sqlite-wal").read_text(), "fresh wal")
        self.assertTrue((self.accounts / "personal" / ".sqlite-maintenance.lock").is_symlink())

    def test_refuses_a_home_signed_in_as_another_account(self):
        self.write(self.accounts / "personal" / "auth.json", login_file("me@work.test"))

        result = self.run_tool("personal", "exec", "x")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("different account", result.stderr)

    def test_undoes_a_login_to_the_wrong_account(self):
        (self.accounts / "personal" / "auth.json").unlink()

        result = self.run_tool("personal", "login", FAKE_EMAIL="me@work.test")

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.accounts / "personal" / "auth.json").exists())

    def test_migrates_a_login_left_in_the_shared_home(self):
        self.write(self.shared / "auth.json", login_file("me@work.test"))
        self.assertNotEqual(self.run_tool("work", "exec", "x").returncode, 0)

        # Without /proc (macOS) migrate asks for confirmation instead of checking for running sessions.
        self.assertEqual(self.run_tool("migrate", answer="y\n").returncode, 0)

        self.assertFalse((self.shared / "auth.json").exists())
        self.assertTrue((self.accounts / "work" / "auth.json.before-migrate").exists())
        self.assertEqual(self.ran(self.run_tool("work", "exec", "x"))["home"], "work")

    def test_lists_who_each_account_is_signed_in_as(self):
        (self.accounts / "work" / "auth.json").unlink()

        listing = self.run_tool("list").stdout

        self.assertRegex(listing, r"\* personal\s+me@personal.test\s+signed in")
        self.assertRegex(listing, r"work\s+me@work.test\s+signed out")


if __name__ == "__main__":
    unittest.main()
