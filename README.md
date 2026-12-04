# wealthsimple-cli

A **read-only** command line view of your Wealthsimple portfolio (accounts, holdings, balances, performance, activity), with JSON output and an agent skill, so coding agents such as Claude Code, Codex or Cursor can answer questions about your investments.

> **Unofficial.** This project is not affiliated with, endorsed by, or supported by Wealthsimple. "Wealthsimple" is a trademark of Wealthsimple Technologies Inc. and is used here only to describe what the tool works with.
>
> Wealthsimple has no public API. This tool uses the private API behind the Wealthsimple web app, through the community library [ws-api](https://github.com/gboudreau/ws-api-python). That API can change or break at any time, and automated access may go against Wealthsimple's terms of use. Use it only with your own account, at your own risk. Nothing it prints is financial advice.

## Safety
- Sessions are requested with the read-only OAuth scope (`invest.read trade.read tax.read`). The CLI refuses a stored session that has a write scope.
- There is no trade, transfer or withdrawal command.
- Only OAuth tokens are stored, in `~/.config/wealthsimple-cli/session.json` (file 600, folder 700). Your password is never stored. Tokens refresh automatically and the refreshed ones are saved back.
- `.gitignore` excludes session files. Never commit, print or share them.

## Install
Needs Python 3.10+ and git (Linux or macOS).
```bash
git clone https://github.com/MinhTam2773/wealthsimple-cli.git
cd wealthsimple-cli && ./install.sh
```
This makes a venv in the repo, links `wealthsimple-cli` into `~/.local/bin`, and copies the agent skill to `~/.claude/skills`, `~/.codex/skills` and `~/.agents/skills`.

## Sign in (once, with a passkey)
Password sign-in through the API does not work for accounts with SMS two-factor: Wealthsimple never sends the SMS ([ws-api #80](https://github.com/gboudreau/ws-api-python/issues/80)). Use a **passkey** instead. (`auth login --password` remains for accounts that use an authenticator app.)

1. Add a passkey to your Wealthsimple account (security settings in the app or on the web), if you don't have one.
2. Run `wealthsimple-cli auth login --from-file`. It prints a JavaScript snippet and waits about 3 minutes. The challenge inside expires after about 2 minutes, so have Chrome ready.
3. In Chrome, open `https://my.wealthsimple.com/robots.txt` (not the login page: its own passkey prompt blocks this one with "A request is already pending"). Open DevTools (F12) > Console, paste the snippet, and confirm your passkey. A passkey on your phone works through Chrome's QR code.
4. Chrome downloads `ws-passkey.json`. Put it where the CLI waits for it, for example from Windows PowerShell to a remote machine:
   ```powershell
   $f="$HOME\Downloads\ws-passkey.json"; Get-Content $f -Raw | ssh you@your-host "umask 077; cat > ~/.config/wealthsimple-cli/assertion.json"; Remove-Item $f
   ```
   or locally: `mv ~/Downloads/ws-passkey.json ~/.config/wealthsimple-cli/assertion.json`.

The CLI reads the file, deletes it, and saves a read-only session. The passkey result is single-use. Run the steps again if the session ever expires.

## Commands
```
wealthsimple-cli [--json] [--currency CAD|USD] COMMAND
  summary [--since DATE]           total value, net deposits, return
  accounts [--all]                 accounts with value and return
  holdings [--account ID]          positions
  balances ACCOUNT_ID              cash and quantities in one account
  performance [--account ID] [--days N | --start DATE] [--end DATE]
  activity [--account ID]... [-n N] [--since DATE]
  auth login | status | logout
```

## Tests
```bash
.venv/bin/pytest -q
```

## License
GPL-3.0-or-later, the same license as [ws-api](https://github.com/gboudreau/ws-api-python), which this tool depends on. See [LICENSE](LICENSE).
