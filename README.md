<div align="center">

# codex-account

**Run [OpenAI Codex CLI](https://github.com/openai/codex) with several ChatGPT accounts at the same time, sharing one history.**

Personal and work accounts, side by side, with no logging out and in.

[![test](https://github.com/caiohenrqq/codex-account/actions/workflows/test.yml/badge.svg)](https://github.com/caiohenrqq/codex-account/actions/workflows/test.yml)
[![release](https://img.shields.io/github/v/release/caiohenrqq/codex-account)](https://github.com/caiohenrqq/codex-account/releases)
[![python](https://img.shields.io/badge/python-3.11%2B-3776ab)](https://www.python.org/)
[![platforms](https://img.shields.io/badge/platforms-linux%20%7C%20macOS-lightgrey)](#requirements)
[![license](https://img.shields.io/github/license/caiohenrqq/codex-account)](LICENSE)

</div>

```console
$ codex-account list
* personal     me@gmail.com                     signed in
  work         me@company.com                   signed in

$ codex-account personal                         # interactive Codex, personal account
$ codex-account work exec "fix the flaky test"   # meanwhile, another terminal, work account
```

## Why

Codex CLI keeps a single login per Codex home (`~/.codex`). Using a second account means one of these:
- **Logging out and in** every time you switch.
- **A script that swaps `auth.json`.** Only one account can run at a time, and a switch mid-session can pull the login out from under a running session.
- **Separate `CODEX_HOME` folders.** Each one has its own history, config and skills, so nothing carries over between accounts.

`codex-account` gives each account its own home holding only its login, and shares everything else. Accounts run in parallel, and your sessions, config and skills are the same everywhere.

## Features

- **Parallel accounts:** run `personal` and `work` at the same time, in different terminals or agents.
- **One shared history:** start a session on one account and `resume` it on another. Config, skills, hooks and prompts are shared too.
- **Never the wrong account:** every launch checks that the home's login is the email in your config. A `login` to the wrong account is undone on the spot.
- **Nothing is deleted:** if an account home already has files, they're merged into the shared home, and whatever doesn't win is set aside. SQLite databases are never mixed.
- **A single file:** one Python script with no dependencies. It passes your arguments straight to `codex`.

## Requirements

- Linux or macOS. Windows isn't supported, because it relies on symlinks.
- Python 3.11 or newer.
- [Codex CLI](https://github.com/openai/codex) on your `PATH`.

## Quick start

**1. Install** (a single file in `~/.local/bin`, which should be on your `PATH`):

```sh
curl -fsSL https://raw.githubusercontent.com/caiohenrqq/codex-account/v0.2.0/codex-account -o ~/.local/bin/codex-account
chmod +x ~/.local/bin/codex-account
```

<details>
<summary>Or clone it, to update with <code>git pull</code></summary>

```sh
git clone https://github.com/caiohenrqq/codex-account.git ~/src/codex-account
ln -s ~/src/codex-account/codex-account ~/.local/bin/codex-account
```
</details>

**2. List your accounts** in `~/.config/codex-account/config.toml`:

```toml
default = "personal"            # used when you don't name an account (optional)

[accounts]
personal = "me@gmail.com"       # name = the email that account signs in with
work = "me@company.com"
```

Each entry in the `[accounts]` table maps a name to an email string. Names use ASCII letters, digits, underscores
and hyphens, with no leading hyphen. Launcher command names and Codex subcommands such as `list`, `usage`,
`login`, `exec` and `resume` are reserved. If you set `default`, it must be a string naming one of your accounts.

**3. Sign each account in once:**

```sh
codex-account personal login
codex-account work login
```

If `~/.codex` is already signed in (from plain `codex` or a swapping script), run `codex-account migrate` first. See [Coming from a single login or a swapping script](#coming-from-a-single-login-or-a-swapping-script).

## Usage

| Command | What it does |
|---|---|
| `codex-account <account> [args…]` | Runs `codex [args…]` as that account, for example `codex-account work exec "…"` |
| `codex-account [args…]` | Does the same for the config's `default` account |
| `codex-account <account> login` | Signs that account in, and checks it's the email in your config |
| `codex-account list` | Shows every account and who it's signed in as (`*` marks the default) |
| `codex-account list --usage` | Adds the 5-hour and weekly usage windows to each row |
| `codex-account usage [account] [--json]` | Shows the plan, whether the account can run now, its usage windows, the limit reason if any, and available reset credits with expiry |
| `codex-account migrate` | Moves a login out of `~/.codex` into its account's home (one-time) |
| `codex-account --version` | Prints the version |

Any argument that isn't an account name or one of these commands goes to `codex` as-is. To use `codex-account` everywhere, you can add `alias codex=codex-account` to your shell profile.

### Checking usage

`codex-account usage` checks every account. Use `codex-account usage work` to check just `work`. Both `usage` and
`list --usage` read the limits through Codex without spending usage. They show the percentage left in each window
and when it resets in your local time. If a check fails, you'll still see the other accounts, and the command exits
with a nonzero status.

Add `--json` to `usage` for a summary keyed by account name. Reset and expiry times are Unix timestamps in seconds.
Unknown values are `null`, and an account's `error` field is `null` when the check succeeds.

### Keeping a reserve

Add a `[reserve]` table to keep part of an account's usage for yourself. Reserves are off unless you add one. Each value
is the percentage left. A number or pair covers both the 5-hour and the weekly window. A table covers only the windows
it names, so `{ weekly = 10 }` lets you spend the 5-hour window freely but stops at 10% of the week:

```toml
[reserve]
work = [10, 15]                                   # [stop, warn]; a single number sets both
personal = { weekly = 10 }                        # weekly window only
shared = { five_hour = [5, 10], weekly = [15, 20] }
```

When you start or resume a session on that account, `codex-account` checks its usage first. It warns at or below the
warn value, and refuses to start at or below the stop value. While the session runs, it checks again every 5 minutes.
It warns once when usage reaches the warn value. At the stop value it interrupts Codex, as Ctrl-C would, restores the
terminal and tells you to resume the session on another account. Set `CODEX_ACCOUNT_IGNORE_RESERVE=1` to skip the
reserve for one run. If the usage check fails, the session starts with a notice. Commands that don't run a session,
such as `login` or `mcp`, never check. `usage` shows each account's reserve.

### Resuming on another account

Sessions live in the shared history. Use the account name and session ID to resume a specific session on that account.

```sh
codex-account <account> exec resume <session-id> …
```

A resumed session can repeat actions it already took. With parallel runs, `--last` can pick a different session
from the one you intended to resume.

## How it works

```text
~/.codex/                          shared home: config.toml, skills/, sessions/, history databases…
~/.local/share/codex-cli-accounts/
├── personal/   auth.json  (private)   config.toml → ~/.codex/config.toml, sessions/ → ~/.codex/sessions, …
└── work/       auth.json  (private)   config.toml → ~/.codex/config.toml, sessions/ → ~/.codex/sessions, …
```

`codex-account work …` runs `codex` with `CODEX_HOME=~/.local/share/codex-cli-accounts/work`.

- **Private to each account:** its login files (`auth*`), its app-server daemon state and its temp folders.
- **Shared:** everything else is a symlink into `~/.codex`, refreshed on every launch, so entries Codex adds later are shared too.

The swapping-launcher problem can't happen: no file is swapped, and no lock is needed.

If an account home already holds real files where links belong, they're merged into the shared home first:
- **Folders:** merged entry by entry.
- **Ordinary files:** the newer copy wins.
- **SQLite databases** (`.sqlite`, `-wal`, `-shm`, `-journal`): the shared copy always wins. A database's files are never split up.

Anything that doesn't win goes to `~/.local/share/codex-cli-accounts/.set-aside/`.

## Coming from a single login or a swapping script

If `~/.codex/auth.json` holds a login, `codex-account` refuses to run until you migrate:

1. Exit every Codex session that uses `~/.codex`, including the background daemon (`codex app-server daemon stop`). On Linux, `migrate` checks this itself and lists any PIDs still running. On macOS, it asks you to confirm.
2. Run `codex-account migrate`. The login moves into its account's home. If that home already held an older copy, it's kept as `auth.json.before-migrate`.

Afterwards, plain `codex` is signed out on purpose. If it stayed signed in, the same login token would live in two places, and when one copy refreshes the token, the other gets signed out.

## FAQ

<details>
<summary><b>Does each account see the other's sessions?</b></summary>

Yes. That's the point: history, sessions and config are shared, and only the login is separate. If you want fully separate histories, give each account its own plain `CODEX_HOME` instead.
</details>

<details>
<summary><b>Can I run the same account twice at once?</b></summary>

Yes. That's ordinary Codex behaviour: two sessions in one Codex home.
</details>

<details>
<summary><b>Is my login sent anywhere?</b></summary>

No. The script only reads the email inside your local `auth.json` to check it's the right account. It never sends anything over the network: Codex itself does all the signing in.
</details>

<details>
<summary><b>How do I go back to a single account?</b></summary>

1. Exit Codex.
2. Move one account's `auth.json` back to `~/.codex/auth.json`.
3. Delete `~/.local/share/codex-cli-accounts/`. The account folders hold only symlinks and login files; your history stays in `~/.codex`.
</details>

## Troubleshooting

| Message | Fix |
|---|---|
| `The shared home still holds a login` | Run `codex-account migrate` once. |
| `Codex is running on the shared home (PIDs …)` | Exit those sessions, or the daemon (`codex app-server daemon stop`), then migrate again. |
| `<account> is not signed in` | Run `codex-account <account> login`. |
| `…signed in as a different account than the config says` | Check the email in `config.toml`, or sign that account in again. |
| `No config at …` | Create `~/.config/codex-account/config.toml` (see [Quick start](#quick-start)). |

## Fair use

This tool is for people who genuinely use several accounts, such as personal and work. Don't use it to rotate accounts in order to get around usage limits. Check OpenAI's terms for the plans you use.

This is an independent project, not affiliated with or endorsed by OpenAI.

## Contributing

Issues and pull requests are welcome. Run the tests with:

```sh
python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
