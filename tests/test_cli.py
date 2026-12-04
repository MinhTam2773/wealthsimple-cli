import json
import os
import stat

import pytest
from click.testing import CliRunner

from wealthsimple_cli import cli as cli_mod
from wealthsimple_cli import store


def m(x, cur="CAD"):
    return {"amount": str(x), "cents": None, "currency": cur}


class FakeWS:
    scope = "invest.read trade.read tax.read"

    def get_token_info(self):
        return {"identity_canonical_id": "identity-1", "scope": self.scope, "expires_in": 1800}

    def get_accounts(self, open_only=True):
        return [{
            "id": "tfsa-1", "number": "ABC123", "description": "TFSA: self-directed",
            "unifiedAccountType": "SELF_DIRECTED_TFSA", "status": "open", "currency": "CAD",
            "financials": {"currentCombined": {
                "netLiquidationValue": m(1100), "netDeposits": m(1000),
                "simpleReturns": {"amount": m(100), "rate": 0.1}}},
        }, {"id": "cc-1", "unifiedAccountType": "CREDIT_CARD", "financials": {"currentCombined": None}}]

    def get_identity_current_financials(self, currency, account_ids=None, start_date=None):
        return {"netLiquidationValueV2": m(1100), "netDeposits": m(1000),
                "simpleReturns": {"amount": m(100), "rate": 0.1, "asOf": "2026-12-02", "referenceDate": None}}

    def do_graphql_query(self, name, variables, path, kind, load_all_pages=False):
        self.last = (name, variables)
        small = {"security": {"id": "sec-s-1", "stock": {"symbol": "VFV", "name": "Vanguard S&P 500"},
                              "quoteV2": {"price": "150", "currency": "CAD"}},
                 "quantity": "2", "totalValue": m(300), "bookValue": m(250), "averagePrice": m(125),
                 "unrealizedReturns": m(50), "percentageOfAccount": 27.3, "accounts": [{"id": "tfsa-1"}]}
        big = dict(small, security={"id": "sec-s-2", "stock": {"symbol": "XEQT", "name": "iShares"}},
                   totalValue=m(800), bookValue=m(0), quoteV2=None)
        return [small, big]

    def get_account_balances(self, account_id):
        return {"sec-c-cad": "12.5", "[sec-z-btc]": "0.1", "[sec-s-1]": "2"}

    def get_security_market_data(self, security_id, use_cache=True):
        return {"stock": {"symbol": "BTC"}} if security_id == "sec-z-btc" else {}

    def get_identity_historical_financials(self, account_ids, currency, start_date=None, end_date=None):
        assert account_ids, "empty account list returns no points"
        return [{"date": "2026-11-01", "netLiquidationValueV2": m(1000), "netDepositsV2": m(1000)},
                {"date": "2026-12-01", "netLiquidationValueV2": m(1250), "netDepositsV2": m(1100)}]

    def get_activities(self, ids, how_many=50, start_date=None):
        return [{"occurredAt": "2026-12-01", "type": "DIY_BUY", "eTransferEmail": "x@y", "amount": "300"}]


@pytest.fixture
def fake(monkeypatch):
    ws = FakeWS()
    monkeypatch.setattr(cli_mod, "api", lambda: ws)
    return ws


def run(*args):
    r = CliRunner().invoke(cli_mod.cli, ["--json", *args])
    return r.exit_code, json.loads(r.output)


def test_summary(fake):
    code, out = run("summary")
    assert code == 0
    assert out["value"] == 1100 and out["return_rate"] == 0.1 and out["since"] == "all-time"


def test_accounts_tolerates_missing_financials(fake):
    code, out = run("accounts")
    assert code == 0
    assert out[0]["value"] == 1100 and out[0]["return_amount"] == 100
    assert out[1]["value"] is None


def test_holdings_sorted_and_requests_security_data(fake):
    code, out = run("holdings", "--account", "tfsa-1")
    assert code == 0
    assert [p["symbol"] for p in out] == ["XEQT", "VFV"]
    assert out[1]["unrealized_rate"] == 0.2 and out[0]["unrealized_rate"] is None
    name, variables = fake.last
    assert name == "FetchIdentityPositions"
    assert variables["includeSecurity"] is True and variables["accountIds"] == ["tfsa-1"]


def test_balances(fake):
    code, out = run("balances", "tfsa-1")
    assert code == 0 and out["CAD cash"] == 12.5 and out["BTC"] == 0.1 and out["[sec-s-1]"] == 2


def test_performance_gain_excludes_deposits(fake):
    code, out = run("performance", "--days", "30")
    assert code == 0
    assert out["deposits_in_window"] == 100 and out["market_gain"] == 150
    assert len(out["series"]) == 2


def test_activity_drops_private_fields(fake):
    code, out = run("activity", "-n", "5")
    assert code == 0
    assert "eTransferEmail" not in out[0] and out[0]["type"] == "DIY_BUY"


def test_bad_date(fake):
    code, out = run("summary", "--since", "12/01/2026")
    assert code == 1 and out["type"] == "invalid_input"


def test_no_write_commands():
    names = set(cli_mod.cli.commands)
    assert names == {"auth", "accounts", "summary", "holdings", "balances", "performance", "activity"}


def test_store_permissions(tmp_path, monkeypatch):
    monkeypatch.setenv("WEALTHSIMPLE_CLI_HOME", str(tmp_path / "cfg"))
    store.save('{"access_token": "t"}')
    p = store.session_path()
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(p.parent).st_mode) == 0o700
    os.chmod(p, 0o644)
    assert store.load() == '{"access_token": "t"}'
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    assert store.delete() and not p.exists()


def test_not_signed_in(tmp_path, monkeypatch):
    monkeypatch.setenv("WEALTHSIMPLE_CLI_HOME", str(tmp_path))
    code, out = run("summary")
    assert code == 1 and out["type"] == "not_signed_in"


def test_refuses_write_scope(tmp_path, monkeypatch):
    from ws_api import WealthsimpleAPI

    monkeypatch.setenv("WEALTHSIMPLE_CLI_HOME", str(tmp_path))
    store.save("{}")
    ws = FakeWS()
    ws.scope = WealthsimpleAPI.SCOPE_READ_WRITE
    monkeypatch.setattr(WealthsimpleAPI, "from_token", staticmethod(lambda *a, **k: ws))
    code, out = run("accounts")
    assert code == 1 and out["type"] == "unsafe_session"


def test_login_needs_terminal():
    r = CliRunner().invoke(cli_mod.cli, ["--json", "auth", "login"], input="")
    assert r.exit_code == 1 and json.loads(r.output)["type"] == "needs_human"



def test_login_defaults_to_passkey(monkeypatch, fake):
    from ws_api import WealthsimpleAPI

    calls = []
    monkeypatch.setattr(WealthsimpleAPI, "login_with_passkey",
                        staticmethod(lambda *a, **k: calls.append(k["scope"])))
    monkeypatch.setattr(cli_mod, "sys", type("S", (), {"stdin": type("I", (), {"isatty": staticmethod(lambda: True)})})())
    code, out = run("auth", "login")
    assert code == 0 and out["signed_in"] is True
    assert calls == [WealthsimpleAPI.SCOPE_READ_ONLY]


def test_password_login_without_code_explains_sms(monkeypatch):
    from ws_api import OTPRequiredException, WealthsimpleAPI

    def refuse(*a, **k):
        raise OTPRequiredException("2FA code required")

    monkeypatch.setattr(WealthsimpleAPI, "login", staticmethod(refuse))
    monkeypatch.setattr(cli_mod, "sys", type("S", (), {"stdin": type("I", (), {"isatty": staticmethod(lambda: True)})})())
    r = CliRunner().invoke(cli_mod.cli, ["--json", "auth", "login", "--password"], input="me@x.com\npw\n\n")
    assert r.exit_code == 1
    err = json.loads(r.output.strip().splitlines()[-1])
    assert err["type"] == "login_failed" and "SMS" in err["error"]
