#!/usr/bin/env python3
"""wealthsimple-cli: read-only view of a Wealthsimple portfolio.

Wealthsimple has no public API. This wraps the community library ws-api
(github.com/gboudreau/ws-api-python), which calls the same GraphQL API the
web app uses. Sessions are requested with the read-only OAuth scope, and the
CLI has no command that places trades or moves money.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import date, datetime, timedelta
from typing import Any

import click

from wealthsimple_cli import __version__, store

_state: dict[str, Any] = {"json": False, "currency": "CAD"}


# ---------- output ----------

def emit(data: Any) -> None:
    if _state["json"]:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2, default=str))
        return
    if isinstance(data, list):
        for item in data:
            click.echo(json.dumps(item, ensure_ascii=False, default=str))
    elif isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, (list, dict)):
                click.echo(f"{k}:")
                click.echo(json.dumps(v, ensure_ascii=False, indent=2, default=str))
            else:
                click.echo(f"{k}: {v}")
    else:
        click.echo(str(data))


def fail(message: str, error_type: str = "runtime_error") -> None:
    if _state["json"]:
        click.echo(json.dumps({"error": message, "type": error_type}, ensure_ascii=False))
    else:
        click.echo(f"Error: {message}", err=True)
    raise SystemExit(1)


def money(m: Any) -> float | None:
    if not isinstance(m, dict) or m.get("amount") is None:
        return None
    return round(float(m["amount"]), 2)


def ratio(num: float | None, den: float | None) -> float | None:
    if num is None or not den:
        return None
    return round(num / den, 6)


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        fail(f"Bad date {value!r}: use YYYY-MM-DD.", "invalid_input")


# ---------- session ----------

def api():
    """Signed-in, read-only WealthsimpleAPI client. Refreshes and re-saves tokens."""
    from ws_api import ManualLoginRequired, WealthsimpleAPI, WSAPISession

    try:
        sess = WSAPISession.from_json(store.load())
        ws = WealthsimpleAPI.from_token(sess, persist_session_fct=store.save)
    except store.NotSignedIn as exc:
        fail(str(exc), "not_signed_in")
    except ManualLoginRequired:
        fail("Wealthsimple session expired. Run `wealthsimple-cli auth login` again.", "not_signed_in")
    scope = str((ws.get_token_info() or {}).get("scope") or "")
    if "write" in scope:
        fail("Stored session has a write scope. Run `wealthsimple-cli auth login` to get a read-only one.", "unsafe_session")
    return ws


def run(fn, *args, **kwargs):
    from ws_api import CurlException, WSApiException

    try:
        return fn(*args, **kwargs)
    except WSApiException as exc:
        fail(f"Wealthsimple API error: {exc.args[0] if exc.args else exc}", "api_error")
    except CurlException as exc:
        fail(str(exc), "network_error")


# ---------- shaping ----------

def shape_account(a: dict) -> dict:
    cur = (a.get("financials") or {}).get("currentCombined") or {}
    ret = cur.get("simpleReturns") or {}
    return {
        "id": a.get("id"),
        "number": a.get("number"),
        "description": a.get("description"),
        "type": a.get("unifiedAccountType"),
        "status": a.get("status"),
        "currency": a.get("currency"),
        "value": money(cur.get("netLiquidationValue")),
        "net_deposits": money(cur.get("netDeposits")),
        "return_amount": money(ret.get("amount")),
        "return_rate": ret.get("rate"),
    }


def shape_position(p: dict) -> dict:
    sec = p.get("security") or {}
    stock = sec.get("stock") or {}
    book = money(p.get("bookValue"))
    unreal = money(p.get("unrealizedReturns"))
    return {
        "symbol": stock.get("symbol"),
        "name": stock.get("name"),
        "security_id": sec.get("id"),
        "security_type": sec.get("securityType"),
        "quantity": float(p["quantity"]) if p.get("quantity") is not None else None,
        "price": float(sec["quoteV2"]["price"]) if (sec.get("quoteV2") or {}).get("price") is not None else None,
        "price_currency": (sec.get("quoteV2") or {}).get("currency"),
        "value": money(p.get("totalValue")),
        "book_value": book,
        "average_price": money(p.get("averagePrice")),
        "unrealized_return": unreal,
        "unrealized_rate": ratio(unreal, book),
        "currency": (p.get("totalValue") or {}).get("currency"),
        "percent_of_account": p.get("percentageOfAccount"),
        "account_ids": [x["id"] for x in (p.get("accounts") or [])],
    }


ACTIVITY_FIELDS = (
    "occurredAt", "accountId", "type", "subType", "status", "description",
    "amount", "amountSign", "currency", "assetSymbol", "assetQuantity", "fees",
)


# ---------- commands ----------

@click.group()
@click.option("--json", "json_flag", is_flag=True, help="Machine-readable JSON output.")
@click.option("--currency", type=click.Choice(["CAD", "USD"]), default="CAD", show_default=True)
@click.version_option(__version__, prog_name="wealthsimple-cli")
def cli(json_flag, currency):
    """Read-only Wealthsimple portfolio: accounts, holdings, balances, performance."""
    _state["json"] = json_flag
    _state["currency"] = currency


@cli.group()
def auth():
    """Sign in, check, or sign out. Login is interactive: a person must do it."""


def passkey_assertion(options: dict, from_file: bool = False) -> dict | None:
    """Print a DevTools snippet for the passkey challenge, then read the pasted result.

    Run it on https://my.wealthsimple.com/robots.txt: the login page starts its own
    passkey request, which makes ours fail with "A request is already pending".
    DevTools' copy() is captured before the await, since it is gone afterwards.
    """
    snippet = (
        "(async () => {\n"
        "  const copyIt = copy;\n"
        f"  const publicKey = PublicKeyCredential.parseRequestOptionsFromJSON({json.dumps(options)});\n"
        "  const credential = await navigator.credentials.get({ publicKey });\n"
        "  window.ws = JSON.stringify(credential.toJSON());\n"
        "  const a = document.createElement('a');\n"
        "  a.href = URL.createObjectURL(new Blob([window.ws], { type: 'application/json' }));\n"
        "  a.download = 'ws-passkey.json';\n"
        "  a.click();\n"
        "  try { copyIt(window.ws); } catch (e) {}\n"
        "  console.info('Saved ws-passkey.json to Downloads (' + window.ws.length + ' characters).');\n"
        "})();"
    )
    click.echo("Within 2 minutes: open https://my.wealthsimple.com/robots.txt in Chrome, press F12 > Console,")
    click.echo("paste this snippet, confirm your passkey, then paste the result below.\n")
    click.echo(snippet + "\n")
    if from_file:
        store.home().mkdir(parents=True, exist_ok=True)
        os.chmod(store.home(), 0o700)
        drop = store.home() / "assertion.json"
        click.echo(f"Waiting up to 3 minutes for the result in {drop} ...")
        for _ in range(180):
            if drop.exists() and drop.stat().st_size:
                time.sleep(1)
                value = drop.read_text(encoding="utf-8-sig").strip()
                drop.unlink()
                if value:
                    break
                click.echo("Got an empty result (the clipboard was empty). Still waiting...", err=True)
            time.sleep(1)
        else:
            return None
    else:
        value = click.prompt("Paste the result (hidden)", hide_input=True, default="", show_default=False).strip()
    try:
        data = json.loads(value) if value else None
        if isinstance(data, str):  # pasted a JSON string of the JSON
            data = json.loads(data)
        resp = data.get("response") if isinstance(data, dict) else None
        click.echo(f"Got {len(value)} characters: type={type(data).__name__}, "
                   f"keys={sorted(data) if isinstance(data, dict) else '-'}, "
                   f"response keys={sorted(resp) if isinstance(resp, dict) else '-'}", err=True)
        return data
    except ValueError:
        click.echo(f"That was {len(value)} characters and not valid JSON (starts with {value[:1]!r}).", err=True)
        return None


PASSWORD_REFUSED = (
    "Wealthsimple refused the password sign-in and sent no code. Either the email or password is wrong, "
    "or the account uses SMS 2FA, which this API cannot do. Use passkey login instead: "
    "`wealthsimple-cli auth login` without --password."
)


@auth.command("login")
@click.option("--password", "use_password", is_flag=True,
              help="Email + password + authenticator-app code instead of a passkey. SMS 2FA does not work.")
@click.option("--from-file", is_flag=True,
              help="Wait for the passkey result in ~/.config/wealthsimple-cli/assertion.json instead of a paste.")
def auth_login(use_password, from_file):
    """Interactive sign-in with a Wealthsimple passkey. Saves only the session tokens.

    Passkey login prints a snippet to run in Chrome DevTools on
    my.wealthsimple.com/robots.txt, then asks you to paste the one-time result.
    """
    from ws_api import LoginFailedException, OTPRequiredException, WealthsimpleAPI

    if not sys.stdin.isatty():
        fail("Login must be run by a person in an interactive terminal.", "needs_human")
    if not use_password:
        try:
            WealthsimpleAPI.login_with_passkey(
                None, lambda options: passkey_assertion(options, from_file),
                persist_session_fct=store.save, scope=WealthsimpleAPI.SCOPE_READ_ONLY,
            )
        except LoginFailedException as exc:
            fail(f"Passkey login failed: {exc.args[0] if exc.args else exc}", "login_failed")
        accounts = run(api().get_accounts)
        emit({"signed_in": True, "scope": "read-only", "accounts": len(accounts), "session_file": str(store.session_path())})
        return
    email = click.prompt("Wealthsimple email")
    password = click.prompt("Password", hide_input=True)
    approve = lambda: click.echo("Approve this sign-in in the Wealthsimple app (waiting up to 2 minutes)...")  # noqa: E731
    otp = None
    for _ in range(3):
        try:
            WealthsimpleAPI.login(
                email, password, otp_answer=otp, persist_session_fct=store.save,
                scope=WealthsimpleAPI.SCOPE_READ_ONLY, approval_callback=approve,
            )
            break
        except OTPRequiredException:
            # ws-api raises this for any invalid_grant, including a wrong password,
            # and the API never triggers an SMS. Only an authenticator app can answer.
            otp = click.prompt("Authenticator app code (press Enter if you don't use one)",
                               default="", show_default=False).strip()
            if not otp:
                fail(PASSWORD_REFUSED, "login_failed")
        except LoginFailedException as exc:
            detail = exc.response.get("error") if isinstance(exc.response, dict) else None
            if otp and detail == "invalid_grant":
                fail(PASSWORD_REFUSED, "login_failed")
            fail(f"Login failed{': ' + str(detail) if detail else ''}.", "login_failed")
    else:
        fail("Login failed after 3 attempts.", "login_failed")
    del password
    accounts = run(api().get_accounts)
    emit({"signed_in": True, "scope": "read-only", "accounts": len(accounts), "session_file": str(store.session_path())})


@auth.command("status")
def auth_status():
    """Check the saved session works (refreshing it if needed)."""
    ws = api()
    info = ws.get_token_info() or {}
    emit({
        "signed_in": True,
        "scope": info.get("scope"),
        "expires_in_seconds": info.get("expires_in"),
        "session_file": str(store.session_path()),
    })


@auth.command("logout")
def auth_logout():
    """Delete the saved session tokens."""
    emit({"signed_out": store.delete()})


@cli.command()
@click.option("--all", "include_closed", is_flag=True, help="Include closed accounts.")
def accounts(include_closed):
    """Accounts with value, net deposits and all-time return."""
    ws = api()
    emit([shape_account(a) for a in run(ws.get_accounts, open_only=not include_closed)])


@cli.command()
@click.option("--since", help="Return since this date (YYYY-MM-DD). Default: all time.")
def summary(since):
    """Total portfolio value, net deposits and return across all accounts."""
    parse_date(since)
    ws = api()
    cur = run(ws.get_identity_current_financials, _state["currency"], start_date=since)
    ret = cur.get("simpleReturns") or {}
    value, deposits = money(cur.get("netLiquidationValueV2")), money(cur.get("netDeposits"))
    emit({
        "currency": _state["currency"],
        "value": value,
        "net_deposits": deposits,
        "return_amount": money(ret.get("amount")),
        "return_rate": ret.get("rate"),
        "since": ret.get("referenceDate") or since or "all-time",
        "as_of": ret.get("asOf"),
    })


@cli.command()
@click.option("--account", "account_id", help="Only this account id (see `accounts`).")
def holdings(account_id):
    """Positions: symbol, quantity, price, value, book value, unrealized return."""
    ws = api()
    variables = {
        "identityId": ws.get_token_info().get("identity_canonical_id"),
        "currency": _state["currency"],
        "first": 100,
        "filter": {"securityIds": None},
        "includeAccountData": True,
        "includeSecurity": True,
    }
    if account_id:
        variables["accountIds"] = [account_id]
    rows = run(ws.do_graphql_query, "FetchIdentityPositions", variables,
               "identity.financials.current.positions.edges", "array", load_all_pages=True)
    positions = sorted((shape_position(p) for p in rows), key=lambda r: -(r["value"] or 0))
    emit(positions)


@cli.command()
@click.argument("account_id")
def balances(account_id):
    """Cash and security quantities held in one account."""
    ws = api()
    raw = run(ws.get_account_balances, account_id)
    names = {"sec-c-cad": "CAD cash", "sec-c-usd": "USD cash"}

    def label(key: str) -> str:
        if key in names:
            return names[key]
        try:  # ws-api returns "[sec-...]" when it can't name a security (e.g. crypto)
            stock = (ws.get_security_market_data(key.strip("[]")) or {}).get("stock") or {}
            return stock.get("symbol") or key
        except Exception:
            return key

    emit({label(k): float(v) if v is not None else None for k, v in raw.items()})


@cli.command()
@click.option("--account", "account_id", help="One account id; default is all accounts combined.")
@click.option("--days", type=int, default=30, show_default=True, help="Window length, ending today.")
@click.option("--start", help="Start date YYYY-MM-DD (overrides --days).")
@click.option("--end", help="End date YYYY-MM-DD. Default: today.")
def performance(account_id, days, start, end):
    """Value and net deposits over time, plus the gain over the window."""
    end_dt = parse_date(end) or datetime.combine(date.today(), datetime.min.time())
    start_dt = parse_date(start) or end_dt - timedelta(days=days)
    ws = api()
    if account_id:
        rows = run(ws.get_account_historical_financials, account_id, _state["currency"],
                   start_date=start_dt, end_date=end_dt, resolution="DAILY")
    else:
        ids = [a["id"] for a in run(ws.get_accounts)]  # an empty list returns no points
        rows = run(ws.get_identity_historical_financials, ids, _state["currency"],
                   start_date=start_dt, end_date=end_dt)
    series = [{"date": r.get("date"), "value": money(r.get("netLiquidationValueV2")),
               "net_deposits": money(r.get("netDepositsV2"))} for r in rows]
    out: dict[str, Any] = {"currency": _state["currency"], "account": account_id or "all",
                           "start": start_dt.date().isoformat(), "end": end_dt.date().isoformat()}
    pts = [p for p in series if p["value"] is not None and p["net_deposits"] is not None]
    if len(pts) >= 2:
        first, last = pts[0], pts[-1]
        gain = round((last["value"] - last["net_deposits"]) - (first["value"] - first["net_deposits"]), 2)
        out.update({"start_value": first["value"], "end_value": last["value"],
                    "deposits_in_window": round(last["net_deposits"] - first["net_deposits"], 2),
                    "market_gain": gain, "market_gain_rate": ratio(gain, first["value"])})
    out["series"] = series
    emit(out)


@cli.command()
@click.option("--account", "account_ids", multiple=True, help="Account id; repeatable. Default: all open accounts.")
@click.option("-n", "--limit", type=int, default=20, show_default=True)
@click.option("--since", help="Only activity on or after YYYY-MM-DD.")
def activity(account_ids, limit, since):
    """Recent trades, deposits, dividends and other activity."""
    start = parse_date(since)
    ws = api()
    ids = list(account_ids) or [a["id"] for a in run(ws.get_accounts)]
    rows = run(ws.get_activities, ids, how_many=limit, start_date=start)
    emit([{k: r.get(k) for k in ACTIVITY_FIELDS} for r in rows[:limit]])


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
