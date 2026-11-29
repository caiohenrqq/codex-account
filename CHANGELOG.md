# Changelog

## 0.2.0 (2026-11-29)

- **`usage`** reads plans, usage windows and reset credits for one or all accounts, with optional JSON output.
- **`list --usage`** adds the 5-hour and weekly windows to the account list.
- **Config checks** report invalid TOML, invalid value types, unsafe account names and names reserved for commands.
- **Resuming sessions** is now covered in the README, including how to pick a specific account and session.

## 0.1.0 (2026-11-29)

First release.

- **Per-account homes:** each account runs in its own Codex home. Accounts work in parallel, and no login is ever swapped.
- **Shared history:** config, skills, sessions and the history databases are shared through symlinks into `~/.codex`.
- **Login checks:** every launch checks that the home's login matches the email in your config, and a `login` to the wrong account is undone.
- **`migrate`:** moves a login out of a shared home left behind by a swapping launcher.
- **Safe merging:** folders merge entry by entry and the newer file wins; SQLite databases are never mixed. Whatever doesn't win is set aside, never deleted.
- **Platforms:** Linux and macOS, with Python 3.11 or newer and no dependencies.
