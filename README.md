# codex-account

Run [Codex CLI](https://github.com/openai/codex) with more than one ChatGPT account on the same machine, such as a personal and a work account, **at the same time**, while keeping one shared local history.

```sh
codex-account personal               # interactive Codex as your personal account
codex-account work exec "fix the bug" # a non-interactive run as your work account, in parallel
codex-account resume --last          # the default account
```

## How it works

Each account gets its own Codex home (`CODEX_HOME`), under `~/.local/share/codex-cli-accounts/<account>/`.

- **Private to each account:** its login (`auth.json` and every other `auth*` file), its app-server daemon state and its temp folders.
- **Shared:** everything else (`config.toml`, skills, hooks, `sessions/`, `history.jsonl` and the history databases). These entries are symlinks into one shared home, `~/.codex` by default.

So a session started on one account can be resumed on another, and nothing is ever swapped. Two accounts never fight over one login file, and running both at once is safe.

On every launch the script:
1. links any new shared entry into the account home;
2. checks that the account's login is the email listed in your config, so a home can never quietly run as the wrong account;
3. runs `codex` with that account's home.

When an account home has real files where shared links belong, they are merged into the shared home:
- **Folders:** merged entry by entry.
- **Ordinary files:** the newer copy wins.
- **SQLite databases** (`.sqlite`, `-wal`, `-shm`): the shared copy always wins.

Whatever doesn't win is kept in `~/.local/share/codex-cli-accounts/.set-aside/`. Nothing is deleted.

## Install

Requires Python 3.11 or newer and Codex CLI on your `PATH`. On Linux, the `migrate` safety check reads `/proc`.

```sh
git clone https://github.com/caiohenrqq/codex-account.git ~/src/codex-account
ln -s ~/src/codex-account/codex-account ~/.local/bin/codex-account
mkdir -p ~/.config/codex-account
cp ~/src/codex-account/config.example.toml ~/.config/codex-account/config.toml
$EDITOR ~/.config/codex-account/config.toml
```

Then sign each account in once:

```sh
codex-account personal login
codex-account work login
codex-account list
```

`login` checks that you signed in to the email the config lists, and removes the login if you didn't.

## Moving from a swapping launcher

Older launchers kept every account in `~/.codex` and swapped `auth.json` on each switch. That meant a single lock that stopped two accounts from running together. If `~/.codex/auth.json` still holds a login:

1. Exit every Codex session and daemon that uses `~/.codex`. `migrate` refuses while one is running and lists their PIDs.
2. Run `codex-account migrate`. It moves that login into its account's home and keeps the account's older copy as `auth.json.before-migrate`.

Afterwards plain `codex` (without this script) is signed out on purpose. If it were signed in too, the same login token could live in two places, and one of them would eventually be signed out. Use `codex-account`, or alias `codex` to it.

## Fair use

This is for people who genuinely have several accounts, such as personal and work. Don't use it to rotate accounts in order to get around usage limits; check OpenAI's terms for your plans.

## License

MIT
