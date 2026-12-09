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
VERSION = subprocess.run(
    [sys.executable, SCRIPT, "--version"], capture_output=True, text=True, check=True
).stdout.split()[-1]

FAKE_CODEX = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import base64, json, os, select, signal, sys, time
    home = os.environ["CODEX_HOME"]
    account = os.path.basename(home)
    if sys.argv[-1:] == ["app-server"]:
        mode = os.environ.get("FAKE_USAGE_" + account.upper())
        stdin = open(sys.stdin.fileno(), "rb", buffering=0, closefd=False)

        def log(event):
            with open(os.environ["FAKE_TRACE"], "a") as trace:
                print(json.dumps(event), file=trace)

        def receive():
            request = json.loads(stdin.readline())
            log(request)
            return request

        def send(**message):
            print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)

        log({"home": home, "args": sys.argv[1:], "pid": os.getpid()})
        initialize = receive()
        assert initialize["method"] == "initialize"
        if select.select([stdin], [], [], 0.05)[0]:
            raise RuntimeError("another request arrived before the initialize reply")
        send(method="account/updated", params={"token": "secret-notification"})
        send(id=initialize["id"], result={})
        assert receive() == {"jsonrpc": "2.0", "method": "initialized"}
        read = receive()
        assert read["method"] == "account/rateLimits/read"
        send(method="account/rateLimits/updated", params={"token": "secret-notification"})
        if mode == "timeout":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            time.sleep(60)
        elif mode == "error":
            print("secret-stderr", file=sys.stderr)
            send(id=read["id"], error={"code": -32603, "message": "secret-error"})
        else:
            left_file = os.environ.get("FAKE_LEFT_" + account.upper())
            left = int(open(left_file).read()) if left_file else None
            result = {
                "accountId": "secret-account-id",
                "ordinaryUsageAllowed": account == "personal",
                "rateLimits": {
                    "primary": {
                        "usedPercent": 40 if account == "personal" else 100,
                        "windowDurationMins": 10080,
                        "resetsAt": 1700604800,
                    },
                    "secondary": {"usedPercent": 25, "windowDurationMins": 300, "resetsAt": 1700018000},
                    "planType": "plus",
                    "rateLimitReachedType": None if account == "personal" else "rate_limit_reached",
                    "credits": {"balance": "secret-balance"},
                },
                "rateLimitResetCredits": {
                    "availableCount": 1,
                    "credits": [
                        {"title": "Full reset", "status": "available", "expiresAt": 1702592000,
                         "id": "secret-credit-id"},
                        {"title": "Old reset", "status": "redeemed", "expiresAt": 1702592000},
                    ],
                },
            }
            if left is not None:
                for window in ("primary", "secondary"):
                    result["rateLimits"][window]["usedPercent"] = 100 - left
            five_hour_left = os.environ.get("FAKE_FIVE_HOUR_LEFT_" + account.upper())
            if five_hour_left:
                result["rateLimits"]["secondary"]["usedPercent"] = 100 - int(five_hour_left)
            if mode == "missing":
                del result["ordinaryUsageAllowed"]
                del result["rateLimits"]["secondary"]
                result["rateLimitResetCredits"]["credits"] = None
            send(id=read["id"], result=result)
        assert stdin.read() == b""
        log({"closed": account})
        sys.exit(0)
    if sys.argv[1:2] == ["login"]:
        payload = base64.urlsafe_b64encode(json.dumps({"email": os.environ["FAKE_EMAIL"]}).encode()).decode()
        with open(os.path.join(home, "auth.json"), "w") as stream:
            json.dump({"tokens": {"id_token": "h." + payload.rstrip("=") + ".s"}}, stream)
        sys.exit(0)
    def interrupted(*_):
        print(json.dumps({"home": os.path.basename(home), "interrupted": True}), flush=True)
        sys.exit(130)
    signal.signal(signal.SIGINT, interrupted)
    time.sleep(float(os.environ.get("FAKE_SLEEP", "0")))
    print(json.dumps({"home": os.path.basename(home), "args": sys.argv[1:]}))
    """
)


def login_file(email):
    payload = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode().rstrip("=")
    return json.dumps({"tokens": {"id_token": f"header.{payload}.signature"}})


class CodexAccountTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.shared = self.root / "shared"
        self.accounts = self.root / "data" / "codex-cli-accounts"
        (self.root / "config" / "codex-account").mkdir(parents=True)
        self.config = self.root / "config" / "codex-account" / "config.toml"
        self.config.write_text(
            'default = "personal"\n[accounts]\npersonal = "me@personal.test"\nwork = "me@work.test"\n'
        )
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "codex").write_text(FAKE_CODEX)
        (bin_dir / "codex").chmod(0o755)
        self.trace = self.root / "app-server.jsonl"
        home = self.root / "home"
        home.mkdir()
        self.env = dict(
            os.environ,
            HOME=str(home),
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            XDG_CONFIG_HOME=str(self.root / "config"),
            XDG_DATA_HOME=str(self.root / "data"),
            CODEX_SHARED_HOME=str(self.shared),
            FAKE_TRACE=str(self.trace),
            TZ="UTC0",
        )
        self.write(self.shared / "config.toml", "model = 'shared'")
        self.write(self.accounts / "personal" / "auth.json", login_file("me@personal.test"))
        self.write(self.accounts / "work" / "auth.json", login_file("me@work.test"))

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_tool(self, *args, answer="", usage_timeout=None, **env):
        invocation = [sys.executable]
        if usage_timeout is not None:
            invocation.extend([
                "-c",
                "import runpy, sys; sys.argv = sys.argv[1:]; "
                "main = runpy.run_path(sys.argv[0])['main']; "
                f"main.__globals__['USAGE_TIMEOUT'] = {usage_timeout!r}; sys.exit(main())",
            ])
        return subprocess.run(
            [*invocation, str(SCRIPT), *args],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            input=answer,
            timeout=30,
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

        result = self.run_tool("list")

        self.assertEqual(result.returncode, 0)
        self.assertRegex(result.stdout, r"\* personal\s+me@personal.test\s+signed in")
        self.assertRegex(result.stdout, r"work\s+me@work.test\s+signed out")
        self.assertFalse(self.trace.exists())

    def test_usage_sends_only_the_read_exchange_to_the_named_account(self):
        result = self.run_tool("usage", "work", TZ="AST4")
        self.assertEqual(result.returncode, 0, result.stderr)
        started, initialize, initialized, read, closed = map(json.loads, self.trace.read_text().splitlines())
        self.assertEqual(started["home"], str(self.accounts / "work"))
        self.assertEqual(started["args"], ["-c", 'cli_auth_credentials_store="file"', "app-server"])
        self.assertEqual(initialize, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"clientInfo": {"name": "codex-account", "version": VERSION}},
        })
        self.assertEqual(initialized, {"jsonrpc": "2.0", "method": "initialized"})
        self.assertEqual(read, {"jsonrpc": "2.0", "id": 2, "method": "account/rateLimits/read"})
        self.assertEqual(closed, {"closed": "work"})
        self.assertIn("work (plus)\n  Can run now: no", result.stdout)
        self.assertIn("5 h: 75% left, resets 2023-11-14 23:13-04:00", result.stdout)
        self.assertIn("weekly: 0% left, resets 2023-11-21 18:13-04:00", result.stdout)
        self.assertIn("Limit reason: rate_limit_reached", result.stdout)
        self.assertIn("Full reset (expires 2023-12-14 18:13-04:00)", result.stdout)
        self.assertNotIn("Old reset", result.stdout)

    def test_usage_json_summarizes_all_accounts(self):
        result = self.run_tool("usage", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = {
            "plan": "plus", "can_run": True,
            "five_hour": {"percent_left": 75, "resets_at": 1700018000},
            "weekly": {"percent_left": 60, "resets_at": 1700604800},
            "limit_reason": None,
            "reset_credits": {
                "available_count": 1,
                "credits": [{"title": "Full reset", "expires_at": 1702592000}],
            },
            "error": None,
            "reserve": None,
        }
        self.assertEqual(json.loads(result.stdout), {
            "personal": expected,
            "work": {
                **expected, "can_run": False, "limit_reason": "rate_limit_reached",
                "weekly": {"percent_left": 0, "resets_at": 1700604800},
            },
        })
        self.assertNotIn("secret", result.stdout + result.stderr)

    def test_usage_checks_each_identity_before_starting_codex(self):
        self.write(self.accounts / "personal" / "auth.json", login_file("me@work.test"))
        (self.accounts / "work" / "auth.json").unlink()

        result = self.run_tool("usage", "--json")

        self.assertNotEqual(result.returncode, 0)
        summary = json.loads(result.stdout)
        self.assertIn("different account", summary["personal"]["error"])
        self.assertIn("not signed in", summary["work"]["error"])
        self.assertIsNone(summary["personal"]["can_run"])
        self.assertFalse(self.trace.exists())

    def test_usage_never_starts_codex_with_a_shared_login(self):
        self.write(self.shared / "auth.json", login_file("me@work.test"))

        result = self.run_tool("usage", "work", "--json")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("shared home still holds a login", json.loads(result.stdout)["work"]["error"])
        self.assertFalse(self.trace.exists())

    def test_usage_timeout_kills_the_server_and_continues(self):
        result = self.run_tool("usage", "--json", usage_timeout=0.75, FAKE_USAGE_PERSONAL="timeout")

        self.assertNotEqual(result.returncode, 0)
        summary = json.loads(result.stdout)
        self.assertEqual(summary["personal"]["error"], "app-server timed out")
        self.assertIsNone(summary["work"]["error"])
        started = json.loads(self.trace.read_text().splitlines()[0])
        with self.assertRaises(ProcessLookupError):
            os.kill(started["pid"], 0)

    def test_usage_hides_error_payload_and_continues(self):
        result = self.run_tool("usage", "--json", FAKE_USAGE_PERSONAL="error")

        self.assertNotEqual(result.returncode, 0)
        summary = json.loads(result.stdout)
        self.assertEqual(summary["personal"]["error"], "app-server request failed")
        self.assertIsNone(summary["personal"]["weekly"])
        self.assertIsNone(summary["work"]["error"])
        self.assertNotIn("secret", result.stdout + result.stderr)

    def test_usage_reports_an_unexpected_response_as_unknown(self):
        result = self.run_tool("usage", "work", "--json", FAKE_USAGE_WORK="missing")

        self.assertNotEqual(result.returncode, 0)
        summary = json.loads(result.stdout)["work"]
        self.assertEqual(summary["error"], "unexpected app-server response")
        self.assertEqual({value for key, value in summary.items() if key != "error"}, {None})

    def test_list_with_usage_keeps_both_rows_when_one_account_fails(self):
        result = self.run_tool("list", "--usage", FAKE_USAGE_PERSONAL="error")

        self.assertNotEqual(result.returncode, 0)
        personal, work = result.stdout.splitlines()
        self.assertRegex(personal, r"\* personal\s+me@personal.test\s+signed in")
        self.assertIn("5 h: unknown  |  weekly: unknown", personal)
        self.assertRegex(work, r"work\s+me@work.test\s+signed in")
        self.assertIn("5 h: 75% left, resets 2023-11-15 03:13+00:00", work)
        self.assertIn("weekly: 0% left, resets 2023-11-21 22:13+00:00", work)

    def test_usage_rejects_an_unknown_account(self):
        result = self.run_tool("usage", "missing")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unknown account 'missing'", result.stderr)
        self.assertFalse(self.trace.exists())

    def assert_config_error(self, config, message):
        self.config.write_text(config)
        result = self.run_tool("list")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(self.config), result.stderr)
        self.assertIn(message, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def reserve(self, value, left):
        self.config.write_text(self.config.read_text() + f"[reserve]\nwork = {value}\n")
        left_file = self.root / "left"
        left_file.write_text(str(left))
        return left_file

    def test_reserve_refuses_to_start_a_session_at_or_below_its_stop(self):
        left = self.reserve("[10, 15]", 10)
        result = self.run_tool("work", "exec", "hi", FAKE_LEFT_WORK=str(left))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("work has 10% left in its 5 h window", result.stderr)
        self.assertIn("reserve stops runs at 10% left and warns at 15%", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_reserve_warns_between_stop_and_warn_and_still_runs(self):
        left = self.reserve("[10, 15]", 15)
        result = self.run_tool("work", "exec", "hi", FAKE_LEFT_WORK=str(left))
        self.assertEqual(self.ran(result), {"home": "work", "args": ["-c", 'cli_auth_credentials_store="file"', "exec", "hi"]})
        self.assertIn("work has 15% left", result.stderr)

    def test_reserve_can_be_ignored_for_one_run(self):
        left = self.reserve("12", 5)
        result = self.run_tool("work", "exec", "hi", FAKE_LEFT_WORK=str(left), CODEX_ACCOUNT_IGNORE_RESERVE="1")
        self.ran(result)
        self.assertFalse(self.trace.exists())

    def test_reserve_runs_with_a_notice_when_usage_is_unknown(self):
        self.reserve("[10, 15]", 50)
        result = self.run_tool("work", "exec", "hi", FAKE_USAGE_WORK="error")
        self.ran(result)
        self.assertIn("usage is unknown (app-server request failed); its reserve was not checked", result.stderr)

    def test_reserve_checks_only_accounts_with_one_and_only_session_commands(self):
        self.reserve("[10, 15]", 5)
        self.ran(self.run_tool("personal", "exec", "hi"))
        self.ran(self.run_tool("work", "mcp", "list"))
        self.assertFalse(self.trace.exists())

    def test_reserve_warns_once_then_interrupts_a_running_session(self):
        left = self.reserve("[10, 15]", 50)
        script = (
            "import runpy, sys; sys.argv = sys.argv[1:]; main = runpy.run_path(sys.argv[0])['main']; "
            "main.__globals__['RESERVE_INTERVAL'] = 0.3; sys.exit(main())"
        )
        tool = subprocess.Popen(
            [sys.executable, "-c", script, str(SCRIPT), "work", "exec", "hi"],
            env={**self.env, "FAKE_LEFT_WORK": str(left), "FAKE_SLEEP": "20"},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        time.sleep(1)
        left.write_text("14")
        time.sleep(1.5)
        left.write_text("9")
        stdout, stderr = tool.communicate(timeout=15)
        self.assertEqual(tool.returncode, 130)
        self.assertEqual(json.loads(stdout.strip().splitlines()[-1]), {"home": "work", "interrupted": True})
        self.assertEqual(stderr.count("work has 14% left"), 1)
        self.assertIn("work has 9% left", stderr)
        self.assertIn("interrupting Codex. Resume the session on another account.", stderr)

    def test_weekly_reserve_ignores_the_five_hour_window(self):
        left = self.reserve("{ weekly = 10 }", 50)
        result = self.run_tool("work", "exec", "hi", FAKE_LEFT_WORK=str(left), FAKE_FIVE_HOUR_LEFT_WORK="3")
        self.ran(result)
        self.assertNotIn("left in its", result.stderr)

    def test_weekly_reserve_refuses_to_start_at_its_stop(self):
        left = self.reserve("{ weekly = 10 }", 10)
        result = self.run_tool("work", "exec", "hi", FAKE_LEFT_WORK=str(left), FAKE_FIVE_HOUR_LEFT_WORK="80")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("work has 10% left in its weekly window", result.stderr)
        self.assertIn("Its weekly reserve stops runs at 10% left.", result.stderr)

    def test_reserve_names_the_window_that_reaches_stop_first(self):
        left = self.reserve("{ five_hour = [5, 20], weekly = [10, 15] }", 12)
        result = self.run_tool("work", "exec", "hi", FAKE_LEFT_WORK=str(left), FAKE_FIVE_HOUR_LEFT_WORK="4")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("work has 4% left in its 5 h window", result.stderr)

    def test_usage_shows_the_reserve(self):
        self.reserve("[10, 15]", 50)
        text = self.run_tool("usage", "work", FAKE_LEFT_WORK=str(self.root / "left"))
        self.assertIn("5 h reserve: stops runs at 10% left, warns at 15%", text.stdout)
        self.assertIn("weekly reserve: stops runs at 10% left, warns at 15%", text.stdout)
        data = json.loads(self.run_tool("usage", "--json").stdout)
        self.assertEqual(data["work"]["reserve"], {
            "five_hour": {"stop": 10, "warn": 15}, "weekly": {"stop": 10, "warn": 15},
        })
        self.assertIsNone(data["personal"]["reserve"])

    def test_usage_shows_a_weekly_only_reserve(self):
        self.reserve("{ weekly = 10 }", 50)
        data = json.loads(self.run_tool("usage", "--json").stdout)
        self.assertEqual(data["work"]["reserve"], {"weekly": {"stop": 10, "warn": 10}})

    def test_config_validates_reserves(self):
        for value, message in [
            ("{ x = 1 }", "must name windows from five_hour, weekly"),
            ("{}", "must name windows from five_hour, weekly"),
            ("{ weekly = [15, 10] }", "stop percentage before the warn one"),
            ("{ weekly = 100 }", "must be a percentage"),
            ("[15, 10]", "stop percentage before the warn one"),
            ("100", "must be a percentage"),
            ("true", "must be a percentage"),
            ("[1, 2, 3]", "must be a percentage"),
        ]:
            self.config.write_text('default = "personal"\n[accounts]\npersonal = "me@personal.test"\n'
                                   'work = "me@work.test"\n' + f"[reserve]\nwork = {value}\n")
            result = self.run_tool("list")
            self.assertNotEqual(result.returncode, 0, value)
            self.assertIn(message, result.stderr, value)
        self.config.write_text('[accounts]\npersonal = "me@personal.test"\n[reserve]\nother = 10\n')
        self.assertIn("not one of the accounts", self.run_tool("list").stderr)

    def test_config_reports_invalid_toml(self):
        self.assert_config_error("[accounts", "invalid TOML")

    def test_config_requires_accounts_to_be_a_table(self):
        self.assert_config_error('accounts = ["work"]', "[accounts] must be a table")

    def test_config_requires_email_values_to_be_strings(self):
        for value in ("123", "true", "[]", "{}"):
            with self.subTest(value=value):
                self.assert_config_error(f"[accounts]\nwork = {value}", "email for account 'work' must be a string")

    def test_config_requires_a_string_default(self):
        for value in ("123", "true", "[]", "{}"):
            with self.subTest(value=value):
                self.assert_config_error(f'default = {value}\n[accounts]\nwork = "x@y"', "default must be a string")

    def test_config_requires_a_configured_default(self):
        self.assert_config_error('default = "other"\n[accounts]\nwork = "x@y"', "default 'other' is not one")

    def test_config_rejects_unsafe_account_names(self):
        for name in ("", ".", "..", ".hidden", "../work", "work/personal", "work..other", "-work", "work account"):
            with self.subTest(name=name):
                self.assert_config_error(f'[accounts]\n"{name}" = "x@y"', f"unsafe account name {name!r}")

    def test_config_rejects_command_names(self):
        for name in ("list", "migrate", "usage", "help", "login", "logout", "resume", "exec", "app-server",
                     "fork", "agents", "review", "e"):
            with self.subTest(name=name):
                self.assert_config_error(f'[accounts]\n{name} = "x@y"', f"account name {name!r} is reserved")

    def test_config_accepts_identifiers_and_case_insensitive_emails(self):
        self.config.write_text('default = "Work_2-CLI"\n[accounts]\nWork_2-CLI = "ME@WORK.TEST"')
        self.write(self.accounts / "Work_2-CLI" / "auth.json", login_file("me@work.test"))

        result = self.run_tool("list")

        self.assertEqual(result.returncode, 0)
        self.assertRegex(result.stdout, r"\* Work_2-CLI\s+me@work.test\s+signed in")


if __name__ == "__main__":
    unittest.main()
