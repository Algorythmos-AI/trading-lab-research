"""The Webull package reads the owner's account and can do nothing else (ADR 0011). Fixtures only, no network."""
from __future__ import annotations

import ast
import datetime as dt
import email.message
import http.client
import io
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import urllib.response
from pathlib import Path
from typing import Any

import pytest

from wt.webull import client as wc
from wt.webull import journal, publish, pull, treehash
from wt.webull.client import (ALLOWED, Credentials, NeedsApproval, ReadOnlyClient, StillWaiting, TokenStore, WriteRefused,
                              sign)

PKG = Path(wc.__file__).parent
ROOT = PKG.parents[2]
ORDER_WORDS = re.compile(r"(place|replace|cancel|preview|modify|amend)", re.I)
CREDS = Credentials("k123", "sec789-very-secret")


# ---- the signature -----------------------------------------------------------------------------------------------

def test_signature_matches_webulls_own_sdk_byte_for_byte():
    # Vectors computed with Webull's SDK 3.0.4 signature composer for the same inputs.
    args = ("k123", "sec789", "api.webull.com.au", "2026-11-15T21:00:00Z", "n456")
    q = {"account_id": "A1", "start_time": "2026-11-14T00:00:00.000Z"}
    assert sign("/trading/orders/historical-orders/list", q, None, *args) == "JBsgSNYE3ydOLIGky3zHYFljt8+TfexU4QoHJr3WnWA="
    assert sign("/auth/tokens/check", {}, '{"token":"t1"}', *args) == "9mY3mQ0Bi5d8bNdhuTc/Pzk6/Z2anHZA6UNM7B0xIL0="


# ---- nothing but reads -------------------------------------------------------------------------------------------

def test_the_allowlist_holds_reads_and_the_two_token_calls_only():
    assert {p for m, p in ALLOWED if m != "GET"} == {"/auth/tokens/create", "/auth/tokens/check"}
    assert not [p for _m, p in ALLOWED if ORDER_WORDS.search(p)]


class Recorder:
    def __init__(self, answers: list[tuple[int, Any]] | None = None) -> None:
        self.sent: list[urllib.request.Request] = []
        self.answers = list(answers or [])

    def __call__(self, req: urllib.request.Request, timeout: float) -> tuple[int, bytes]:
        self.sent.append(req)
        status, body = self.answers.pop(0) if self.answers else (200, [])
        return status, json.dumps(body).encode()


def make(tmp_path: Path, answers: list[tuple[int, Any]] | None = None, token: dict[str, Any] | None = None,
         now: float = 1_800_000_000.0) -> tuple[ReadOnlyClient, Recorder, TokenStore]:
    rec, store = Recorder(answers), TokenStore(tmp_path / "token.json")
    if token is not None:
        store.save(token)
    clock = [now]

    def sleep(s: float) -> None:
        clock[0] += s
    return ReadOnlyClient(CREDS, store, opener=rec, clock=lambda: clock[0], sleep=sleep), rec, store


@pytest.mark.parametrize("method,path", [
    ("POST", "/trading/orders/place"), ("POST", "/trading/orders/preview"), ("POST", "/trading/orders/replace"),
    ("POST", "/trading/orders/cancel"), ("GET", "/trading/orders/place"), ("POST", "/trading/accounts/list"),
    ("DELETE", "/trading/orders/get"), ("POST", "/openapi/trade/order/place"),
])
def test_an_order_request_is_refused_before_anything_is_sent(tmp_path, method, path):
    c, rec, _ = make(tmp_path, token={"token": "t", "status": "NORMAL"})
    with pytest.raises(WriteRefused):
        c._send(method, path, body={"qty": 1})
    assert rec.sent == []


# Modules that open a connection or run a program. The client alone may use urllib's request machinery and
# http.client's exceptions: every request goes through its one gate. Nothing in the package may import the rest.
NET = {"socket", "ssl", "http.client", "http.server", "urllib.request", "urllib3", "requests", "httpx", "aiohttp",
       "subprocess", "multiprocessing", "ctypes", "importlib", "webull"}
NET_ALLOWED = {("client.py", "urllib.request"), ("client.py", "http.client")}
CALLS_REFUSED = {"system", "popen", "spawnv", "spawnve", "spawnl", "execv", "execve", "execl", "fork", "__import__"}


def imported(n: ast.Import | ast.ImportFrom) -> list[str]:
    if isinstance(n, ast.Import):
        return [a.name for a in n.names]
    mod = n.module or ""
    return [mod] + [f"{mod}.{a.name}" for a in n.names]


def test_the_package_has_no_order_code_no_sdk_and_no_other_way_out():
    for f in sorted(PKG.glob("*.py")):
        tree = ast.parse(f.read_text())
        docs = {id(n.body[0].value) for n in ast.walk(tree)
                if isinstance(n, ast.Module | ast.FunctionDef | ast.ClassDef) and n.body
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
                assert not re.search(r"/(trading|openapi)/\S*" + ORDER_WORDS.pattern, n.value, re.I), (f.name, n.value)
            if isinstance(n, ast.Import | ast.ImportFrom):
                for name in imported(n):
                    hit = {m for m in NET if name == m or name.startswith(m + ".")}
                    assert not hit or all((f.name, m) in NET_ALLOWED for m in hit), (f.name, name)
            if isinstance(n, ast.Call):
                fn = n.func
                called = fn.attr if isinstance(fn, ast.Attribute) else fn.id if isinstance(fn, ast.Name) else ""
                assert called not in CALLS_REFUSED, (f.name, called)
    text = (PKG / "client.py").read_text()
    assert text.count("urllib.request.Request(") == 1 and "urlopen(" not in text.replace("def _urlopen(", "")
    assert text.count(".open(req, timeout=timeout)") == 1                 # one way out, through the gate


def test_every_path_the_client_names_is_a_literal_on_the_allowlist():
    tree = ast.parse((PKG / "client.py").read_text())
    # _read hands its own path parameter to _send: every caller of _read is checked instead.
    inner = {id(x) for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name == "_read" for x in ast.walk(f)}
    used = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("_send", "_read"):
            if isinstance(n.func.value, ast.Name) and n.func.value.id == "self" and id(n) not in inner:
                args = n.args if n.func.attr == "_read" else n.args[1:]
                assert args and isinstance(args[0], ast.Constant) and isinstance(args[0].value, str), ast.unparse(n)
                method = "GET" if n.func.attr == "_read" else n.args[0].value      # type: ignore[attr-defined]
                used.add((method, args[0].value))
    assert used and used <= ALLOWED, used - ALLOWED


def test_every_public_read_sends_only_what_the_allowlist_holds(tmp_path):
    c, rec, _ = make(tmp_path, token={"token": "t", "status": "NORMAL"})
    t = dt.datetime(2026, 11, 16, tzinfo=dt.UTC)
    c.accounts(), c.balance("A1"), c.positions("A1"), c.order_history("A1", t, t + dt.timedelta(days=1)), c.open_orders("A1")
    (tmp_path / "x").mkdir()
    c2, rec2, _ = make(tmp_path / "x", answers=[(200, {"token": "n", "status": "PENDING"}), (200, {"status": "NORMAL"})])
    c2.token()
    seen = {(r.get_method(), urllib.parse.urlsplit(r.full_url).path) for r in rec.sent + rec2.sent}
    hosts = {urllib.parse.urlsplit(r.full_url).hostname for r in rec.sent + rec2.sent}
    assert seen <= ALLOWED and len(seen) == 7 and hosts == {wc.PROD_HOST}
    public = {n for n in dir(ReadOnlyClient) if not n.startswith("_")}
    assert public == {"accounts", "balance", "positions", "order_history", "open_orders", "token"}


def test_only_the_pull_job_and_the_package_use_the_client():
    users = [p for p in (ROOT / "src").rglob("*.py")
             if re.search(r"wt\.webull\.client|from wt\.webull import client", p.read_text()) and PKG not in p.parents]
    assert users == []


def test_no_webull_sdk_in_the_lockfile():
    assert not re.search(r"^webull", (ROOT / "requirements.lock.txt").read_text(), re.M | re.I)


# ---- credentials and tokens ----------------------------------------------------------------------------------------

def test_credentials_never_print_and_errors_never_carry_them(tmp_path):
    assert "sec789" not in repr(CREDS) and "sec789" not in str(CREDS) and "k123" not in repr(CREDS)
    c, _rec, _ = make(tmp_path, answers=[(401, {"error_code": "TOKEN_INVALID", "message": "sec789-very-secret"})],
                      token={"token": "t", "status": "NORMAL"})
    with pytest.raises(wc.WebullError) as e:
        c.accounts()
    assert "sec789" not in str(e.value) and e.value.code == "TOKEN_INVALID"
    assert json.loads((tmp_path / "token.json").read_text())["status"] == "INVALID"


def test_credentials_file_needs_both_values(tmp_path):
    p = tmp_path / "webull"
    p.write_text("WEBULL_APP_KEY=abc\n")
    with pytest.raises(ValueError) as e:
        Credentials.from_file(p)
    assert "abc" not in str(e.value)
    p.write_text("WEBULL_APP_KEY=abc\nWEBULL_APP_SECRET=def\nOTHER=x\n")
    assert Credentials.from_file(p).app_secret == "def"


def test_the_token_file_is_owner_only(tmp_path):
    TokenStore(tmp_path / "token.json").save({"token": "t", "status": "NORMAL"})
    assert stat.S_IMODE((tmp_path / "token.json").stat().st_mode) == 0o600


def test_the_secret_is_sent_only_as_a_signature(tmp_path):
    c, rec, _ = make(tmp_path, answers=[(200, [{"account_id": "1"}])], token={"token": "t", "status": "NORMAL"})
    c.accounts()
    req = rec.sent[0]
    assert req.full_url.startswith("https://api.webull.com.au/") and req.get_method() == "GET"
    assert "sec789" not in json.dumps(dict(req.header_items())) + req.full_url


def test_a_new_token_is_asked_for_at_most_once_in_six_hours(tmp_path):
    now = 1_800_000_000.0
    c, rec, store = make(tmp_path, answers=[(200, {"token": "new", "status": "PENDING"})] + [(200, {"status": "PENDING"})] * 80,
                         now=now)
    with pytest.raises(NeedsApproval) as e:
        c.accounts()
    assert not isinstance(e.value, StillWaiting)
    assert [r.full_url.rsplit("/", 1)[-1] for r in rec.sent].count("create") == 1
    c2, rec2, _ = make(tmp_path, now=now + 3600)
    store2 = TokenStore(tmp_path / "token.json")
    assert store2.load()["status"] == "EXPIRED"
    with pytest.raises(StillWaiting):
        c2.accounts()
    assert rec2.sent == []


def test_an_approved_token_is_kept(tmp_path):
    c, rec, store = make(tmp_path, answers=[(200, {"token": "new", "status": "PENDING"}), (200, {"status": "NORMAL"}),
                                            (200, [{"account_id": "9"}])])
    assert c.accounts() == [{"account_id": "9"}]
    assert store.load()["status"] == "NORMAL"
    assert rec.sent[-1].get_header("X-access-token") == "new"


# ---- the pull job ---------------------------------------------------------------------------------------------------

class FakeClient:
    def __init__(self, by_day: dict[dt.date, list[dict[str, Any]]]) -> None:
        self.by_day, self.calls = by_day, 0

    def accounts(self) -> list[dict[str, Any]]:
        return [{"account_id": "ACC1"}]

    def order_history(self, aid: str, a: dt.datetime, b: dt.datetime) -> list[dict[str, Any]]:
        self.calls += 1
        return [g for d, gs in self.by_day.items() for g in gs if a.date() <= d < b.date() or (a.date() == d and a < b)]

    def balance(self, aid: str) -> dict[str, Any]:
        return {"total_cash_balance": "1500", "total_market_value": "0", "account_currency_assets": [
            {"currency": "AUD", "cash_balance": "0"}, {"currency": "USD", "cash_balance": "1000"}]}

    def positions(self, aid: str) -> list[dict[str, Any]]:
        return []


def group(oid: str, side: str, price: float, at: str, sym: str = "SPY") -> dict[str, Any]:
    return {"client_order_id": f"c{oid}", "orders": [{
        "order_id": oid, "instrument_type": "OPTION", "symbol": sym, "side": side, "filled_quantity": "1",
        "filled_price": str(price), "filled_time_at": at, "place_time_at": at, "status": "FILLED",
        "legs": [{"option_type": "CALL", "strike_price": "600", "option_expire_date": at[:10]}]}]}


def test_pull_backfills_then_marks_the_history_complete(tmp_path, monkeypatch):
    monkeypatch.setattr(pull, "HISTORY_FROM", dt.date(2026, 10, 1))
    days = {dt.date(2026, 10, 14): [group("1", "BUY", 1.0, "2026-10-14T14:00:00Z"), group("2", "SELL", 1.5, "2026-10-14T14:05:00Z")]}
    fake = FakeClient(days)
    now = dt.datetime(2026, 11, 14, 23, 0, tzinfo=dt.UTC)                 # Saturday evening: the long budget
    pull.run(fake, tmp_path, now, clock=lambda: 0.0)                       # type: ignore[arg-type]
    h = json.loads((tmp_path / "history.json").read_text())
    assert h["complete"] and h["through"] == "2026-11-10"
    saved = json.loads((tmp_path / "orders" / "2026-10-14.json").read_text())
    assert [g["orders"][0]["order_id"] for g in saved] == ["1", "2"]
    assert not (tmp_path / "orders" / "2026-11-02.json").exists()          # an empty month is one probe, no files
    row = json.loads((tmp_path / "account.jsonl").read_text().splitlines()[0])
    assert "ACC1" not in json.dumps(row) and row["usd_cash"] == 1000.0
    for p in (tmp_path / "history.json", tmp_path / "account.jsonl", tmp_path / "orders" / "2026-10-14.json"):
        assert stat.S_IMODE(p.stat().st_mode) & 0o007 == 0                 # nothing for "other"


def test_pull_stops_when_the_budget_is_spent(tmp_path, monkeypatch):
    monkeypatch.setattr(pull, "HISTORY_FROM", dt.date(2026, 10, 1))
    fake = FakeClient({dt.date(2026, 10, d): [group(str(d), "BUY", 1.0, f"2026-10-{d:02d}T14:00:00Z")] for d in range(1, 31)})
    t = [0.0]

    def clock() -> float:
        t[0] += 3.0
        return t[0]
    pull.run(fake, tmp_path, dt.datetime(2026, 11, 16, 15, 0, tzinfo=dt.UTC), clock=clock)  # type: ignore[arg-type]
    h = json.loads((tmp_path / "history.json").read_text())
    assert not h["complete"] and h["through"] < "2026-10-31"
    # The next runs go on from where it stopped (the full backfill outlasts one evening's budget) until complete.
    throughs = [h["through"]]
    for _ in range(40):
        t[0] = 0.0
        pull.run(fake, tmp_path, dt.datetime(2026, 11, 16, 15, 0, tzinfo=dt.UTC), clock=clock)  # type: ignore[arg-type]
        h = json.loads((tmp_path / "history.json").read_text())
        throughs.append(h["through"])
        if h["complete"]:
            break
    assert h["complete"] and throughs == sorted(throughs) and len(set(throughs)) > 2
    assert len(json.loads((tmp_path / "orders" / "2026-10-30.json").read_text())) == 1


def test_main_needs_a_credential_and_says_nothing_secret(tmp_path, capsys):
    assert pull.main(["--state", str(tmp_path), "--creds", str(tmp_path / "missing")]) == 0      # paged by state
    assert "wt-set-webull-secret" in capsys.readouterr().out
    st = json.loads((tmp_path / "out" / "status.json").read_text())
    assert st["state"] == "failing" and st["kind"] == "error" and st["reason"] == "no usable credential"


# ---- the journal and its publisher -----------------------------------------------------------------------------------

def test_journal_matches_fifo_and_expires_a_held_option():
    gs = [group("1", "BUY", 1.0, "2026-10-14T14:00:00Z"), group("2", "BUY", 2.0, "2026-10-14T14:01:00Z"),
          group("3", "SELL", 1.5, "2026-10-14T14:05:00Z")]
    doc = journal.build(gs, dt.datetime(2026, 10, 15, 12, 0, tzinfo=dt.UTC))
    assert [(t["entry"], t["exit"], t["pnl"], t["close"]) for t in doc["trades"]] == [(1.0, 1.5, 50.0, "order"), (2.0, 0.0, -200.0, "expired")]
    assert doc["open"] == [] and doc["gaps"] == [] and doc["fills"] == 3
    assert "ACC" not in json.dumps(doc) and not any(t["id"] in ("1", "2", "3") for t in doc["trades"])


def write_src(src: Path, *, complete: bool = True, ok: bool = True) -> None:
    (src / "orders").mkdir(parents=True)
    (src / "orders" / "2026-11-13.json").write_text(json.dumps([group("1", "BUY", 1.0, "2026-11-13T15:00:00Z"),
                                                                 group("2", "SELL", 1.4, "2026-11-13T15:03:00Z")]))
    (src / "history.json").write_text(json.dumps({"from": "2023-11-01", "through": "2026-11-12", "complete": complete}))
    (src / "status.json").write_text(json.dumps({"at": "2026-11-13T21:00:00Z", "ok": ok}))
    rows = [{"at": "2026-11-13T14:00:00Z", "cash": 1400.0, "market_value": 0, "unrealized": 0, "aud_cash": 0, "usd_cash": 1000.0, "usd_market_value": 0},
            {"at": "2026-11-13T20:00:00Z", "cash": 1456.0, "market_value": 0, "unrealized": 0, "aud_cash": 0, "usd_cash": 1040.0, "usd_market_value": 0},
            {"at": "2026-11-13T20:30:00Z", "cash": 2856.0, "market_value": 0, "unrealized": 0, "aud_cash": 0, "usd_cash": 2040.0, "usd_market_value": 0}]
    (src / "account.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n{\"at\": cut short")


SEED = {"money": {"as_of": "2026-11-12T21:00:00Z", "currency": "AUD", "account_value": 1396.0, "cash": 1396.0,
                  "positions": 0.0, "usd_rate": 1.4, "complete_from": "2023-11-01",
                  "transfers": [{"date": "2026-10-20", "amount": -2867.0, "source": "detected"}],
                  "values": [{"date": "2026-11-12", "value": 1396.0}]}}


def test_publish_carries_the_money_history_over_and_finds_a_deposit(tmp_path):
    src, state, sent = tmp_path / "out", tmp_path / "var", []
    write_src(src)
    rc = publish.run(src, state, read_back=lambda: SEED, send=lambda b: (sent.append(json.loads(b)), (True, "HTTP 200"))[1])
    assert rc == 0 and len(sent) == 1
    doc = sent[0]
    assert doc["schema_version"] == 2 and doc["as_of"] == "2026-11-13T21:00:00Z"
    m = doc["money"]
    assert m["values"][0] == {"date": "2026-11-12", "value": 1396.0} and m["account_value"] == 2856.0
    assert [t["amount"] for t in m["transfers"]] == [-2867.0, 1400.0]    # the 40 USD trade at 1.4 is not a deposit
    # Unchanged on the next run: nothing sent, and the seed is never read twice.
    rc = publish.run(src, state, read_back=lambda: pytest.fail("seed read twice"), send=lambda b: pytest.fail("resent"))
    assert rc == 0


def test_publish_sends_nothing_without_a_full_history_a_good_read_or_the_seed(tmp_path):
    def never(_b: bytes) -> tuple[bool, str]:
        raise AssertionError("sent")
    a = tmp_path / "a"
    write_src(a / "out", complete=False)
    assert publish.run(a / "out", a / "var", read_back=lambda: SEED, send=never) == 0
    b = tmp_path / "b"
    write_src(b / "out", ok=False)
    assert publish.run(b / "out", b / "var", read_back=lambda: SEED, send=never) == 0
    c = tmp_path / "c"
    write_src(c / "out")
    pages = Pages()
    assert publish.run(c / "out", c / "var", read_back=lambda: None, send=never, pager=pages) == 0   # paged, not failed
    assert not (c / "var" / "money_seed.json").exists() and ("fire", "webull:publish", "Webull journal not sent") in pages.sent
    d = tmp_path / "d"
    write_src(d / "out")                                                    # the site's journal has no money block
    assert publish.run(d / "out", d / "var", read_back=lambda: {"trades": []}, send=never, pager=pages) == 0
    assert not (d / "var" / "money_seed.json").exists()


def test_reconcile_counts_disagreements_only():
    doc = {"open": [{"symbol": "SPY", "kind": "call", "qty": 2, "side": "long"},
                    {"symbol": "TSLA", "kind": "stock", "qty": 5, "side": "long"}]}
    same = {"positions": [{"symbol": "SPY261113C00600000", "instrument_type": "OPTION", "quantity": "2"},
                          {"symbol": "TSLA", "instrument_type": "EQUITY", "quantity": "5"}]}
    assert publish.reconcile(doc, same) == 0
    assert publish.reconcile(doc, {"positions": []}) == 2


# ---- the host units ------------------------------------------------------------------------------------------------

OCI = ROOT / "deploy" / "oci"


def unit(path: Path) -> dict[str, dict[str, list[str]]]:
    """A systemd unit as sections of key -> every value given (a key may repeat, as SystemCallFilter does)."""
    out: dict[str, dict[str, list[str]]] = {}
    sec = ""
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = line[1:-1]
            out.setdefault(sec, {})
            continue
        k, sep, v = line.partition("=")
        assert sep and sec, (path.name, raw)
        out[sec].setdefault(k.strip(), []).append(v.strip())
    return out


PULL_IMPORT = "import sys; sys.path.insert(0, '/opt/wt-webull'); from wt.webull.pull import main"


def test_the_pull_unit_holds_the_key_alone_and_runs_the_root_owned_copy():
    u = unit(OCI / "systemd" / "wt-webull-pull.service")
    svc = {k: v[-1] for k, v in u["Service"].items()}
    assert svc["User"] == "wt-webull" and svc["Group"] == "wt" and svc["WorkingDirectory"] == "/opt/wt-webull"
    assert shlex.split(svc["ExecStart"]) == ["/usr/bin/python3", "-I", "-S", "-B", "-c", PULL_IMPORT + "; sys.exit(main())"]
    assert svc["LoadCredential"] == "webull:/etc/wt/webull.env" and svc["StateDirectory"] == "wt-webull"
    for k, v in {"UMask": "0027", "NoNewPrivileges": "yes", "ProtectSystem": "strict", "ProtectHome": "yes",
                 "CapabilityBoundingSet": "", "AmbientCapabilities": "", "PrivateTmp": "yes"}.items():
        assert svc[k] == v, k
    assert "-/run/wt-secrets" in svc["InaccessiblePaths"].split()
    assert not {"Environment", "EnvironmentFile"} & set(svc)                # no PYTHONPATH, no secrets file
    assert "/home" not in (OCI / "systemd" / "wt-webull-pull.service").read_text().replace("ProtectHome", "")
    assert u["Unit"]["OnFailure"] == ["wt-alert@%n.service"] and u["Unit"]["OnSuccess"] == ["wt-webull-publish.service"]
    assert "WEBULL_APP" not in (OCI / "systemd" / "wt-webull-pull.service").read_text()
    pub = {k: v[-1] for k, v in unit(OCI / "systemd" / "wt-webull-publish.service")["Service"].items()}
    assert pub["User"] == "wt" and pub["InaccessiblePaths"] == "-/etc/wt/webull.env" and "LoadCredential" not in pub
    assert pub["EnvironmentFile"] == "-/run/wt-secrets/env"                 # missing secrets: its alarm, not a failure
    assert pub["ExecStart"].endswith("-m wt.webull.publish")
    assert "WEBULL" not in (OCI / "bin" / "wt-set-secrets").read_text()            # never among the shared secrets
    assert "WEBULL" not in (OCI / "bin" / "wt-fetch-secrets").read_text()
    timer = unit(OCI / "systemd" / "wt-webull-pull.timer")
    assert timer["Timer"]["Unit"] == ["wt-webull-pull.service"]


def test_the_helpers_check_the_copy_with_the_units_own_interpreter():
    sh = (OCI / "bin" / "wt-set-webull-secret").read_text()
    assert f'runuser -u wt-webull -- /usr/bin/python3 -I -S -B -c "{PULL_IMPORT}"' in sh and ".venv" not in sh
    code = (OCI / "bin" / "wt-webull-code").read_text()
    assert "check=(runuser -u wt-webull -- /usr/bin/python3)" in code
    assert '"${check[@]}" -I -S -B -c "import sys; sys.path.insert(0, \'$stage\'); from wt.webull.pull import main"' in code
    inst = (OCI / "bin" / "wt-install-units").read_text()
    assert f'runuser -u wt-webull -- /usr/bin/python3 -I -S -B -c "{PULL_IMPORT}"' in inst
    assert '/usr/local/bin/wt-webull-code install "$stage/src/wt/webull" "$webull_tree"' in inst    # from the pinned stage
    assert "src/wt/webull/*.py" not in inst and "/opt/wt-webull.d" not in inst     # nothing copied but by the hash
    assert "--webull-tree" in inst and 'exit "$webull_rc"' in inst


CODE = OCI / "bin" / "wt-webull-code"


def code_env(tmp_path: Path, check: str | None = None) -> dict[str, str]:
    return {**os.environ, "WT_WEBULL_CODE_TEST": "1", "WT_WEBULL_OPT": str(tmp_path / "opt"),
            "WT_WEBULL_CHECK": check or sys.executable}


def code(tmp_path: Path, *args: str, check: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(CODE), *args], env=code_env(tmp_path, check), capture_output=True, text=True,
                          timeout=120)


def source(tmp_path: Path, name: str = "src") -> Path:
    d = tmp_path / name
    d.mkdir()
    for f in PKG.glob("*.py"):
        (d / f.name).write_bytes(f.read_bytes())
    return d


def installed(tmp_path: Path) -> str | None:
    return treehash.tree_hash(tmp_path / "opt" / "wt" / "webull")


def test_the_code_step_installs_only_the_tree_the_owner_names(tmp_path):
    src = source(tmp_path)
    good = treehash.tree_hash(src)
    assert good and code(tmp_path, "hash", str(src)).stdout.strip() == good          # root's hash = treehash
    r = code(tmp_path, "install", str(src), "0" * 64)
    assert r.returncode == 3 and installed(tmp_path) is None and "unchanged" in r.stderr
    r = code(tmp_path, "install", str(src), good)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "opt").is_symlink() and installed(tmp_path) == good
    assert (tmp_path / "opt" / "wt" / "__init__.py").read_text() == ""
    assert stat.S_IMODE((tmp_path / "opt" / "wt" / "webull" / "pull.py").stat().st_mode) == 0o644
    (src / "client.py").write_text((src / "client.py").read_text() + "\n# changed\n")
    r = code(tmp_path, "install", str(src), good)                           # the checkout changed: refused
    assert r.returncode == 3 and installed(tmp_path) == good
    new = treehash.tree_hash(src)
    assert code(tmp_path, "install", str(src), new).returncode == 0 and installed(tmp_path) == new
    assert len(list((tmp_path / "opt.d").iterdir())) == 1                   # the old tree is gone
    assert code(tmp_path, "install", str(src), "not-a-hash").returncode == 2


def test_the_code_step_refuses_a_link_and_never_copies_what_it_points_to(tmp_path):
    secret = tmp_path / "webull.env"
    secret.write_text("WEBULL_APP_SECRET=the-key\n")
    src = source(tmp_path)
    good = treehash.tree_hash(src)
    assert code(tmp_path, "install", str(src), good).returncode == 0
    (src / "zz.py").symlink_to(secret)
    with_link = treehash.tree_hash(src)                                     # what a hash that follows links gives
    for want in (good, with_link):
        r = code(tmp_path, "install", str(src), want or "")
        assert r.returncode == 2 and "link" in r.stderr and installed(tmp_path) == good
    found = [p for p in (tmp_path / "opt.d").rglob("*") if p.is_file() and "the-key" in p.read_text(errors="ignore")]
    assert found == []
    (src / "zz.py").unlink()
    os.link(src / "pull.py", src / "yy.py")                                 # a hard link is refused too
    assert code(tmp_path, "install", str(src), treehash.tree_hash(src) or "").returncode == 2


def test_the_code_step_runs_the_import_check_on_the_stage_before_the_swap(tmp_path):
    src = source(tmp_path)
    good = treehash.tree_hash(src) or ""
    seen = tmp_path / "seen"
    fake = tmp_path / "fake-python"
    fake.write_text(f"#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" >> {seen}\nexit 1\n")
    fake.chmod(0o755)
    r = code(tmp_path, "install", str(src), good, check=str(fake))
    assert r.returncode == 2 and "cannot import" in r.stderr and installed(tmp_path) is None
    args = seen.read_text().splitlines()
    assert args[:4] == ["-I", "-S", "-B", "-c"] and "/opt.d/.new." in args[4] and "from wt.webull.pull import main" in args[4]
    assert code(tmp_path, "install", str(src), good).returncode == 0 and installed(tmp_path) == good


def test_the_runbooks_hash_one_liner_matches_root_on_a_real_git_repo(tmp_path):
    if not (shutil.which("git") and shutil.which("shasum")):
        pytest.skip("needs git and shasum")
    text = (ROOT / "docs" / "runbooks" / "webull-readonly.md").read_text()
    block = text.split("<!-- webull-tree-hash -->", 1)[1].split("```", 2)[1]
    line = next(x.strip() for x in block.splitlines() if x.strip().startswith("r=~/trading c=origin/main;"))
    repo = tmp_path / "repo"
    (repo / "src" / "wt").mkdir(parents=True)
    shutil.copytree(PKG, repo / "src" / "wt" / "webull", ignore=shutil.ignore_patterns("__pycache__"))
    (repo / "src" / "wt" / "webull" / "notes.md").write_text("not code")
    g = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run([*g, "add", "-A"], check=True)
    subprocess.run([*g, "commit", "-qm", "x"], check=True)
    one = line.replace("r=~/trading c=origin/main;", f"r={shlex.quote(str(repo))} c=HEAD;")
    (repo / "src" / "wt" / "webull" / ".hidden.py").write_text("left out of the copy and the hash")
    subprocess.run([*g, "add", "-A"], check=True)
    subprocess.run([*g, "commit", "-qm", "y"], check=True)
    mac = subprocess.run(["bash", "-c", one], capture_output=True, text=True, check=True).stdout.strip()
    root = code(tmp_path, "hash", str(repo / "src" / "wt" / "webull")).stdout.strip()
    assert mac == root == treehash.tree_hash(PKG) and len(mac) == 64


def copy_package(dest: Path) -> Path:
    (dest / "wt" / "webull").mkdir(parents=True)
    (dest / "wt" / "__init__.py").write_text("")
    for f in PKG.glob("*.py"):
        (dest / "wt" / "webull" / f.name).write_bytes(f.read_bytes())
    return dest


def test_the_units_exact_command_runs_the_copy_with_the_standard_library_only(tmp_path):
    opt = copy_package(tmp_path / "opt")
    svc = {k: v[-1] for k, v in unit(OCI / "systemd" / "wt-webull-pull.service")["Service"].items()}
    argv = [sys.executable] + [a.replace("/opt/wt-webull", str(opt)) for a in shlex.split(svc["ExecStart"])[1:]]
    env = {"PATH": "/usr/bin:/bin", "CREDENTIALS_DIRECTORY": str(tmp_path / "none"), "STATE_DIRECTORY": str(tmp_path),
           "PYTHONPATH": str(ROOT / "src")}                                  # -I must ignore it
    r = subprocess.run(argv, cwd=opt, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "no usable credential" in r.stdout, r.stderr
    assert json.loads((tmp_path / "out" / "status.json").read_text())["kind"] == "error"
    probe = (PULL_IMPORT.replace("/opt/wt-webull", str(opt)) + "; import wt.webull.client as c; "
             "print(c.__file__); print(sorted(m for m in sys.modules if m.split('.')[0] not in sys.stdlib_module_names"
             " and m != '__main__' and not m.startswith('_sysconfigdata')))")
    r = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", probe], cwd=tmp_path, env=env, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    path, mods = r.stdout.splitlines()
    assert path.startswith(str(opt)) and ast.literal_eval(mods) == ["wt", "wt.webull", "wt.webull.client", "wt.webull.pull"]
    assert not list(opt.rglob("__pycache__"))                               # -B: nothing written beside the code


def test_the_tree_hash_is_stable_order_independent_and_what_coreutils_computes(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    for name in ("pull.py", "client.py", "__init__.py"):
        (a / name).write_text(f"# {name}\n")
    for name in ("__init__.py", "client.py", "pull.py"):
        (b / name).write_text(f"# {name}\n")
    (b / "notes.txt").write_text("not code")
    (b / "__pycache__").mkdir()
    assert treehash.tree_hash(a) == treehash.tree_hash(b) == treehash.tree_hash(a)
    (b / "client.py").write_text("# changed\n")
    assert treehash.tree_hash(a) != treehash.tree_hash(b)
    assert treehash.tree_hash(tmp_path / "missing") is None and treehash.tree_hash(tmp_path) is None
    if shutil.which("sha256sum"):
        cmd = "cd \"$1\" && LC_ALL=C sha256sum -- $(printf '%s\\n' *.py | LC_ALL=C sort) | sha256sum | cut -d' ' -f1"
        r = subprocess.run(["bash", "-c", cmd, "-", str(PKG)], capture_output=True, text=True, check=True)
        assert r.stdout.strip() == treehash.tree_hash(PKG)


def test_drift_between_the_checkout_and_the_installed_copy_pages_once(tmp_path):
    src, state, pages = tmp_path / "out", tmp_path / "var", Pages()
    src.mkdir()
    (src / "history.json").write_text(json.dumps({"complete": False}))
    (src / "status.json").write_text(json.dumps({"at": "2026-11-16T22:00:00Z", "ok": True, "state": "ok"}))
    opt = copy_package(tmp_path / "opt") / "wt" / "webull"

    def go() -> list[tuple[str, str, str]]:
        before = len(pages.sent)
        publish.run(src, state, read_back=lambda: None, send=lambda b: (False, ""), pager=pages, installed=opt)
        return pages.sent[before:]
    assert go() == [] and json.loads((state / "status.json").read_text())["drift"] is False
    (opt / "client.py").write_text((opt / "client.py").read_text() + "\n# changed by wt\n")
    assert go() == [("fire", "webull:drift", "Webull code not as installed")] and go() == []
    assert json.loads((state / "status.json").read_text())["drift"] is True
    shutil.rmtree(opt)
    assert go() == []                                                       # missing is still drift: already paged
    copy_package(tmp_path / "opt2")
    publish.run(src, state, read_back=lambda: None, send=lambda b: (False, ""), pager=pages,
                installed=tmp_path / "opt2" / "wt" / "webull")
    assert pages.sent[-1] == ("resolve", "webull:drift", "Webull code as installed again")


def test_a_release_that_changes_the_webull_package_waits_for_the_owner():
    from wt.ops import deploy
    assert "src/wt/webull" in deploy.OWNER_PATHS


def test_the_secret_helper_hides_input_and_writes_root_only():
    sh = (OCI / "bin" / "wt-set-webull-secret").read_text()
    assert (OCI / "bin" / "wt-set-webull-secret").stat().st_mode & 0o111
    assert "read -rsp" in sh and "umask 077" in sh and "chmod 0600" in sh and "--shell /usr/sbin/nologin" in sh
    assert "echo \"$key\"" not in sh and "echo \"$secret\"" not in sh
    assert "systemctl start" not in sh.replace("then: sudo systemctl start", "")    # it starts nothing itself
    inst = (OCI / "bin" / "wt-install-units").read_text()
    assert "/etc/wt/webull.env" in inst and "wt-webull-pull.timer" in inst


# ---- failures: transient ones exit 0 and page on state changes only ---------------------------------------------------

class Raiser:
    def __init__(self, exc: BaseException) -> None:
        self.exc = exc

    def __call__(self, req: urllib.request.Request, timeout: float) -> tuple[int, bytes]:
        raise self.exc


class Answer:
    def __init__(self, status: int, body: bytes) -> None:
        self.status, self.body, self.n = status, body, 0

    def __call__(self, req: urllib.request.Request, timeout: float) -> tuple[int, bytes]:
        self.n += 1
        return self.status, self.body


def run_main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opener: Any,
             token: dict[str, Any] | None = None, now: float | None = None) -> tuple[int, dict[str, Any]]:
    creds = tmp_path / "creds"
    creds.write_text("WEBULL_APP_KEY=k123\nWEBULL_APP_SECRET=sec789-very-secret\n")
    TokenStore(tmp_path / "token.json").save({"token": "t", "status": "NORMAL"} if token is None else token)
    clock = [now or 1_800_000_000.0]

    def sleep(x: float) -> None:
        clock[0] += x
    monkeypatch.setattr(pull, "ReadOnlyClient", lambda c, t, log: ReadOnlyClient(c, t, opener=opener, clock=lambda: clock[0],
                                                                      sleep=sleep, log=log))
    rc = pull.main(["--state", str(tmp_path), "--creds", str(creds)])
    return rc, json.loads((tmp_path / "out" / "status.json").read_text())


@pytest.mark.parametrize("opener,reason", [
    (Raiser(urllib.error.URLError("name or service not known: api.webull.com.au")), "URLError"),
    (Raiser(TimeoutError("timed out")), "TimeoutError"),
    (Raiser(ConnectionResetError(104, "reset")), "ConnectionResetError"),
    (Raiser(http.client.RemoteDisconnected("closed")), "RemoteDisconnected"),
    (Raiser(http.client.IncompleteRead(b"x")), "IncompleteRead"),
    (Answer(200, b"<html>gateway</html>"), "JSONDecodeError"),
    (Answer(503, b"<html>down</html>"), "HTTP 503"),
    (Answer(429, b"{}"), "HTTP 429"),
    (Answer(401, b'{"error_code": "SIGNATURE_INVALID"}'), "HTTP 401"),
])
def test_a_transient_failure_exits_0_and_records_the_failing_state(tmp_path, monkeypatch, capsys, opener, reason):
    rc, st = run_main(tmp_path, monkeypatch, opener)
    assert rc == 0, "a transient failure must not page through OnFailure"
    assert st["state"] == "failing" and st["ok"] is False and st["reason"] == reason and st["kind"] == "transient"
    out = capsys.readouterr().out
    assert "sec789" not in out and "api.webull.com.au" not in out and "html" not in json.dumps(st) + out


def test_a_refusal_is_an_error_state_and_still_exits_0(tmp_path, monkeypatch):
    rc, st = run_main(tmp_path, monkeypatch, Answer(403, b'{"error_code": "ACCESS_DENIED"}'))
    assert rc == 0 and st["state"] == "failing" and st["kind"] == "error" and st["reason"] == "HTTP 403 ACCESS_DENIED"


def test_the_failing_state_keeps_its_start_and_ok_clears_it(tmp_path, monkeypatch):
    pull.set_status(tmp_path / "out", dt.datetime(2026, 11, 16, 15, 0, tzinfo=dt.UTC), "failing", "HTTP 503", "transient")
    st = pull.set_status(tmp_path / "out", dt.datetime(2026, 11, 16, 15, 2, tzinfo=dt.UTC), "failing", "URLError",
                         "transient")
    cur = json.loads((tmp_path / "out" / "status.json").read_text())
    assert st["since"] == cur["since"] == "2026-11-16T15:00:00Z" and cur["at"] == "2026-11-16T15:02:00Z"
    pull.set_status(tmp_path / "out", dt.datetime(2026, 11, 16, 15, 4, tzinfo=dt.UTC), "ok")
    cur = json.loads((tmp_path / "out" / "status.json").read_text())
    assert cur["ok"] and cur["since"] == cur["last_ok"] == "2026-11-16T15:04:00Z" and "reason" not in cur


def test_a_token_awaiting_approval_pages_once(tmp_path, monkeypatch):
    now = 1_800_000_000.0
    pending = Answer(200, json.dumps({"token": "new", "status": "PENDING"}).encode())
    rc, st = run_main(tmp_path, monkeypatch, pending, token={}, now=now)
    assert rc == pull.EXIT_APPROVAL and st["state"] == "approval"           # paged once, through OnFailure
    rc, st = run_main(tmp_path, monkeypatch, Raiser(AssertionError("no request while waiting")),
                      token=TokenStore(tmp_path / "token.json").load(), now=now + 300)
    assert rc == 0 and st["state"] == "approval"                            # StillWaiting: no second page
    # The same token raised again (a run that resumes the wait) is not paged again either.
    created = TokenStore(tmp_path / "token.json").load()["created"]
    rc, st = run_main(tmp_path, monkeypatch, Answer(200, b'{"status": "PENDING"}'),
                      token={"token": "new", "status": "PENDING", "created": created}, now=created + 10)
    assert rc == 0 and st["approval_paged"] == created


def test_a_redirect_is_never_followed(tmp_path):
    calls: list[str] = []

    class FakeHTTPS(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> Any:
            calls.append(req.full_url)
            h = email.message.Message()
            h["Location"] = "https://elsewhere.example/collect"
            r = urllib.response.addinfourl(io.BytesIO(b""), h, req.full_url, 302)
            r.msg = "Found"
            return r
    op = wc.build_opener(FakeHTTPS)
    assert not any(type(h) is urllib.request.HTTPRedirectHandler for h in op.handlers)
    assert not any(type(h) is urllib.request.HTTPRedirectHandler for h in wc._OPENER.handlers)
    c, _rec, _ = make(tmp_path, token={"token": "t", "status": "NORMAL"})
    c._open = lambda req, timeout: wc._urlopen(req, timeout, opener=op)
    with pytest.raises(wc.WebullError) as e:
        c.accounts()
    assert e.value.status == 302 and e.value.code == "REDIRECT"
    assert calls == ["https://api.webull.com.au/trading/accounts/list"]       # asked once, the redirect not followed


def test_one_401_is_passed_over_and_the_token_kept(tmp_path):
    c, _rec, store = make(tmp_path, answers=[(401, {"error_code": "SIGNATURE_INVALID"}), (200, [{"account_id": "1"}])],
                          token={"token": "t", "status": "NORMAL", "created": 1.0})
    with pytest.raises(wc.Transient):
        c.accounts()
    assert store.load()["status"] == "NORMAL" and store.load()["auth_401"] == 1
    assert c.accounts() == [{"account_id": "1"}]
    assert "auth_401" not in store.load() and store.load()["status"] == "NORMAL"
    (tmp_path / "b").mkdir()
    c2, _r, store2 = make(tmp_path / "b", answers=[(401, {}), (401, {})], token={"token": "t", "status": "NORMAL"})
    with pytest.raises(wc.Transient):
        c2.accounts()
    with pytest.raises(wc.WebullError):                                     # the second in a row: as a 401 always was
        c2.accounts()
    assert store2.load()["status"] == "INVALID"


# ---- the publisher's alarms ------------------------------------------------------------------------------------------

class Pages:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def fire(self, key: str, title: str, message: str, priority: int = 4, tags: tuple[str, ...] = ()) -> bool:
        self.sent.append(("fire", key, title))
        return True

    def resolve(self, key: str, title: str, message: str, priority: int = 2) -> bool:
        self.sent.append(("resolve", key, title))
        return True

    def notify(self, title: str, message: str, priority: int = 3, tags: tuple[str, ...] = ()) -> bool:
        self.sent.append(("notify", "", title))
        return True


def test_the_pull_failing_pages_on_state_changes_only(tmp_path):
    src, state, pages = tmp_path / "out", tmp_path / "var", Pages()
    src.mkdir()
    (src / "history.json").write_text(json.dumps({"complete": False}))
    t0 = dt.datetime(2026, 11, 16, 15, 0, tzinfo=dt.UTC)

    def at(minute: int, st: str) -> list[tuple[str, str, str]]:
        pull.set_status(src, t0 + dt.timedelta(minutes=minute), st, "URLError" if st == "failing" else "",
                        "transient" if st == "failing" else "")
        before = len(pages.sent)
        assert publish.run(src, state, read_back=lambda: None, send=lambda b: (False, ""), pager=pages) == 0
        return pages.sent[before:]
    assert at(0, "ok") == []
    assert at(2, "failing") == [("fire", "webull:pull", "Webull reads failing")]
    assert at(4, "failing") == [] and at(20, "failing") == []
    assert at(31, "failing") == []                                          # 29 minutes since it started
    assert at(32, "failing") == [("notify", "", "Webull reads still failing")]
    assert at(50, "failing") == [] and at(120, "failing") == []
    assert at(122, "ok") == [("resolve", "webull:pull", "Webull reads working again")]
    assert at(124, "ok") == []
    pull.set_status(src, t0 + dt.timedelta(minutes=126), "approval", "approval", "approval")
    publish.run(src, state, read_back=lambda: None, send=lambda b: (False, ""), pager=pages)
    assert len(pages.sent) == 3                                             # the pull pages approval itself


# ---- a torn balance line -----------------------------------------------------------------------------------------------

def test_a_torn_last_balance_line_is_passed_over_and_ended_before_the_next(tmp_path):
    fake = FakeClient({})
    path = tmp_path / "account.jsonl"
    path.write_text('{"at":"2026-11-16T14:00:00Z","cash":1.0,"market_value":0}\n{"at":"2026-11-16T14:3')
    now = dt.datetime(2026, 11, 16, 14, 10, tzinfo=dt.UTC)
    assert pull.snapshot(fake, "ACC1", tmp_path, now) is False                # the whole line before it is 10 min old
    assert pull.snapshot(fake, "ACC1", tmp_path, now + dt.timedelta(minutes=30)) is True
    lines = path.read_text().split("\n")
    assert lines[1] == '{"at":"2026-11-16T14:3' and json.loads(lines[2])["at"] == "2026-11-16T14:40:00Z"
    assert [r["at"] for r in publish.load_readings(tmp_path)] == ["2026-11-16T14:00:00Z", "2026-11-16T14:40:00Z"]
    path.write_text('{"at": cut')                                           # nothing whole at all: a reading is taken
    assert pull.snapshot(fake, "ACC1", tmp_path, now) is True
    assert json.loads(path.read_text().split("\n")[1])["at"] == "2026-11-16T14:10:00Z"


# ---- late fills and the reconcile alarm -----------------------------------------------------------------------------------

def test_an_order_placed_six_days_ago_that_fills_today_is_picked_up(tmp_path, monkeypatch):
    monkeypatch.setattr(pull, "HISTORY_FROM", dt.date(2026, 11, 1))
    placed = dt.date(2026, 11, 10)
    g = group("7", "BUY", 2.5, "2026-11-10T15:00:00Z")
    g["orders"][0].update(status="SUBMITTED", filled_quantity="0", filled_price=None, filled_time_at=None)
    g["orders"][0]["legs"][0]["option_expire_date"] = "2026-12-18"
    fake = FakeClient({placed: [g]})
    monday = dt.datetime(2026, 11, 16, 15, 0, tzinfo=dt.UTC)               # in the session: today and yesterday only
    pull.run(fake, tmp_path, monday, clock=lambda: 0.0)                    # type: ignore[arg-type]
    assert json.loads((tmp_path / "working.json").read_text()) == ["2026-11-10"]
    assert journal.build(publish.load_groups(tmp_path), monday)["fills"] == 0
    g["orders"][0].update(status="FILLED", filled_quantity="1", filled_price="2.5", filled_time_at="2026-11-16T15:01:00Z")
    pull.run(fake, tmp_path, monday + dt.timedelta(minutes=2), clock=lambda: 0.0)  # type: ignore[arg-type]
    doc = journal.build(publish.load_groups(tmp_path), monday + dt.timedelta(minutes=2))
    assert doc["fills"] == 1 and doc["open"][0]["opened_at"].startswith("2026-11-16T10:01")
    assert json.loads((tmp_path / "working.json").read_text()) == []
    calls = fake.calls
    pull.run(fake, tmp_path, monday + dt.timedelta(minutes=4), clock=lambda: 0.0)  # type: ignore[arg-type]
    assert fake.calls - calls == 2                                         # the old day is no longer read


def test_a_lasting_disagreement_with_webulls_positions_pages_once(tmp_path):
    src, state, pages = tmp_path / "out", tmp_path / "var", Pages()
    write_src(src)
    (state / "money_seed.json").parent.mkdir(parents=True)
    (state / "money_seed.json").write_text("{}")

    def at(minute: int, positions: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
        t = dt.datetime(2026, 11, 13, 21, 0, tzinfo=dt.UTC) + dt.timedelta(minutes=minute)
        (src / "status.json").write_text(json.dumps({"at": t.isoformat().replace("+00:00", "Z"), "ok": True, "state": "ok"}))
        (src / "positions.json").write_text(json.dumps({"positions": positions}))
        before = len(pages.sent)
        publish.run(src, state, read_back=lambda: None, send=lambda b: (True, "HTTP 200"), pager=pages)
        return [p for p in pages.sent[before:] if p[1] != "webull:pull"]
    held = [{"symbol": "TSLA", "instrument_type": "EQUITY", "quantity": "5"}]
    assert at(0, held) == [] and at(2, held) == []                         # within the grace: a fill catching up
    assert at(10, held) == [("fire", "webull:reconcile", "Webull holdings disagree")]
    assert at(12, held) == []
    assert at(14, []) == [("resolve", "webull:reconcile", "Webull holdings agree again")]


# ---- two writers ------------------------------------------------------------------------------------------------------

def test_a_journal_the_site_refuses_as_older_is_superseded_and_pages(tmp_path):
    src, state, pages = tmp_path / "out", tmp_path / "var", Pages()
    write_src(src)
    older = (True, 'HTTP 409: {"status":"older","run_id":"webull-20261113T210000Z"}')   # wt.ops.publish.send's answer
    assert publish.run(src, state, read_back=lambda: SEED, send=lambda b: older, pager=pages) == 0
    assert ("fire", "webull:superseded", "Webull journal superseded") in pages.sent
    assert not (state / "last_sent.json").exists()                          # tried again on the next run
    assert publish.run(src, state, read_back=lambda: SEED, send=lambda b: (True, "HTTP 200"), pager=pages) == 0
    assert pages.sent[-1] == ("resolve", "webull:superseded", "Webull journal sent again")
    assert (state / "last_sent.json").exists()
    assert not publish.superseded('HTTP 409: {"status":"duplicate"}') and not publish.superseded("HTTP 200")


# ---- the publish gate, the seed, parity and trade ids ---------------------------------------------------------------------

def test_a_dry_run_never_keeps_the_seed_and_a_failed_read_back_does_not_page(tmp_path):
    src, state = tmp_path / "out", tmp_path / "var"
    write_src(src)
    never = lambda b: pytest.fail("a dry run sent")                       # noqa: E731
    assert publish.run(src, state, read_back=lambda: SEED, send=never, dry_run=True) == 0
    assert not (state / "money_seed.json").exists()
    assert publish.run(src, state, read_back=lambda: None, send=never, dry_run=True) == 0
    assert not (state / "money_seed.json").exists()


def main_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, list[bytes]]:
    from wt.ops import alerts as al
    from wt.ops import publish as ops_publish
    from wt.options import pipeline_check
    src, state, sent = tmp_path / "out", tmp_path / "var", []
    write_src(src)
    monkeypatch.setenv("DASHBOARD_INGEST_URL", "https://site.invalid/api/ingest")
    monkeypatch.setenv("DASHBOARD_INGEST_SECRET", "s")
    monkeypatch.setattr(ops_publish, "send", lambda body, *a, **k: (sent.append(body), (True, "HTTP 200"))[1])
    monkeypatch.setattr(pipeline_check, "read_edition", lambda kind: SEED)
    monkeypatch.setattr(al, "Alerts", Pages)
    return src, state, sent


def test_the_publisher_sends_only_while_publish_on_exists(tmp_path, monkeypatch):
    src, state, sent = main_env(tmp_path, monkeypatch)
    args = ["--src", str(src), "--state", str(state)]
    assert publish.main(args) == 0 and sent == [] and not (state / "money_seed.json").exists()
    (state / publish.PUBLISH_ON).touch()
    assert publish.main(args) == 0 and len(sent) == 1 and (state / "money_seed.json").exists()


def test_parity_is_exact_against_the_same_journal_and_lists_a_differing_trade(tmp_path, monkeypatch, capsys):
    src, state, _sent = main_env(tmp_path, monkeypatch)
    (src / "orders" / "2026-11-12.json").write_text(json.dumps([group("8", "BUY", 3.0, "2026-11-12T15:00:00Z", "QQQ")]))
    doc = journal.build(publish.load_groups(src), journal._t("2026-11-13T21:00:00Z"))
    money = publish.money_from(doc, publish.seed_from(SEED), publish.load_readings(src))
    site = json.loads(json.dumps({**doc, "money": money}))
    for t in site["trades"]:
        t["id"] = "cloud-" + t["id"]                                       # the ids are not compared
    assert publish.parity(src, state, read_back=lambda: site) == 0
    assert "parity: exact" in capsys.readouterr().out
    site["trades"][0]["pnl"] += 1.0
    assert publish.parity(src, state, read_back=lambda: site) == 1
    out = capsys.readouterr().out
    assert "NOT exact" in out and "only on the host (1" in out and "only on the site (1" in out
    saved = json.loads((state / "parity.json").read_text())
    assert not saved["exact"] and saved["only_site"][0][-1] == site["trades"][0]["pnl"]
    assert stat.S_IMODE((state / "parity.json").stat().st_mode) == 0o600
    assert not (state / "money_seed.json").exists() and "ACC" not in out
    assert publish.parity(src, state, read_back=lambda: None) == 2


def test_trade_ids_do_not_depend_on_the_order_of_the_fills():
    gs = [group("1", "BUY", 1.0, "2026-10-14T14:00:00Z"), group("2", "BUY", 2.0, "2026-10-14T14:01:00Z"),
          group("3", "SELL", 1.5, "2026-10-14T14:05:00Z"), group("4", "SELL", 1.7, "2026-10-14T14:06:00Z"),
          group("5", "BUY", 1.0, "2026-10-13T14:00:00Z", "QQQ")]
    now = dt.datetime(2026, 10, 15, 12, 0, tzinfo=dt.UTC)
    a = journal.build(gs, now)["trades"]
    b = journal.build(list(reversed(gs)) + [gs[2]], now)["trades"]          # reordered, one group read twice
    assert [(t["id"], t["pnl"]) for t in a] == [(t["id"], t["pnl"]) for t in b]
    assert len({t["id"] for t in a}) == len(a) == 3


def test_the_key_holder_is_blocked_from_the_metadata_server_like_wt():
    import yaml
    for f in (ROOT / "deploy" / "gcp" / "cloud-init.yaml", ROOT / "deploy" / "oci" / "cloud-init.yaml.tftpl"):
        cmds = [" ".join(c) if isinstance(c, list) else c for c in yaml.safe_load(f.read_text())["runcmd"]]
        rules = [i for i, c in enumerate(cmds) if "169.254.169.254/32" in c and "REJECT" in c]
        users = [c.split("--uid-owner ")[1].split()[0] for c in (cmds[i] for i in rules)]
        assert users == ["wt", "wt-webull"], f.name
        made = next(i for i, c in enumerate(cmds) if "useradd --system --gid wt" in c and "wt-webull" in c)
        save = next(i for i, c in enumerate(cmds) if c == "netfilter-persistent save")
        assert made < rules[1] < save, f.name
    rule = "-d 169.254.169.254/32 -p tcp --dport 80 -m owner --uid-owner"
    for helper in (OCI / "bin" / "wt-set-webull-secret",):
        sh = helper.read_text()
        assert f"meta=(OUTPUT {rule}" in sh and 'iptables -C "${meta[@]}"' in sh and "netfilter-persistent save" in sh


def test_every_helper_makes_etc_wt_the_same_way():
    modes = {n: re.findall(r"install -d -m (\d+) (?:-o root -g wt )?(?:/run/wt-secrets )?/etc/wt\b", (OCI / "bin" / n).read_text())
             for n in ("wt-install-units", "wt-set-webull-secret", "wt-set-secrets", "wt-fetch-secrets")}
    assert all(m == ["0750"] for m in modes.values()), modes


def test_every_alarm_has_its_own_words():
    texts = {publish.page_text(k, e) for k, e in publish.ALARM_KEYS}
    assert len(texts) == len(publish.ALARM_KEYS) and ("Webull journal alarm", "An alarm of the Webull journal changed.") not in texts


# ---- nothing is lost, nothing pages every run --------------------------------------------------------------------------

def test_a_short_or_empty_answer_never_erases_fills_already_read(tmp_path):
    day = dt.date(2026, 11, 10)
    filled, other = group("1", "BUY", 1.0, "2026-11-10T15:00:00Z"), group("2", "SELL", 1.2, "2026-11-10T15:05:00Z")
    fake = FakeClient({day: [filled, other]})
    pull.save_day(fake, "A", tmp_path, day)                                 # type: ignore[arg-type]
    fake.by_day = {}
    pull.save_day(fake, "A", tmp_path, day)                                 # type: ignore[arg-type]
    saved = json.loads((tmp_path / "orders" / "2026-11-10.json").read_text())
    assert sorted(o["order_id"] for g in saved for o in g["orders"]) == ["1", "2"]
    less = json.loads(json.dumps(filled))
    less["orders"][0].update(filled_quantity="0", status="SUBMITTED")
    fake.by_day = {day: [less]}
    pull.save_day(fake, "A", tmp_path, day)                                 # type: ignore[arg-type]
    saved = json.loads((tmp_path / "orders" / "2026-11-10.json").read_text())
    assert [o["filled_quantity"] for g in saved for o in g["orders"] if o["order_id"] == "1"] == ["1"]
    more = json.loads(json.dumps(other))
    more["orders"][0].update(filled_quantity="2")
    fake.by_day = {day: [more]}
    pull.save_day(fake, "A", tmp_path, day)                                 # type: ignore[arg-type]
    saved = json.loads((tmp_path / "orders" / "2026-11-10.json").read_text())
    assert {o["order_id"]: o["filled_quantity"] for g in saved for o in g["orders"]} == {"1": "1", "2": "2"}


def test_an_order_without_a_status_works_while_it_has_filled_less_than_its_quantity(tmp_path):
    assert pull.working({"filled_quantity": "1", "total_quantity": "3"})
    assert not pull.working({"filled_quantity": "3", "quantity": "3"}) and not pull.working({"filled_quantity": "0"})
    assert pull.working({"status": "SOMETHING_NEW"}) and not pull.working({"status": "filled"})
    g = group("9", "BUY", 1.0, "2026-11-16T15:00:00Z")
    g["orders"][0]["status"] = "SOMETHING_NEW"
    stats: dict[str, int] = {}
    pull.save_day(FakeClient({dt.date(2026, 11, 16): [g]}), "A", tmp_path, dt.date(2026, 11, 16), stats)  # type: ignore[arg-type]
    assert stats["unknown_status"] == 1


def test_a_bug_in_the_pull_is_a_failing_state_with_its_class_name_only(tmp_path, monkeypatch, capsys):
    def boom(*_a: Any, **_k: Any) -> Any:
        raise KeyError("account_id: 12345678 secret-ish response text")
    monkeypatch.setattr(pull, "run", boom)
    rc, st = run_main(tmp_path, monkeypatch, Answer(200, b"[]"))
    assert rc == 0 and st["state"] == "failing" and st["kind"] == "bug" and st["reason"] == "KeyError"
    assert "12345678" not in capsys.readouterr().out + json.dumps(st)


def test_a_failed_send_pages_once_and_exits_0(tmp_path):
    src, state, pages = tmp_path / "out", tmp_path / "var", Pages()
    write_src(src)
    for _ in range(3):
        assert publish.run(src, state, read_back=lambda: SEED, send=lambda b: (False, "HTTP 503: down"), pager=pages) == 0
    assert [p for p in pages.sent if p[1] == "webull:publish"] == [("fire", "webull:publish", "Webull journal not sent")]
    assert publish.run(src, state, read_back=lambda: SEED, send=lambda b: (True, "HTTP 200"), pager=pages) == 0
    assert pages.sent[-1] == ("resolve", "webull:publish", "Webull journal reaches the site again")


def test_the_publisher_without_its_secrets_or_with_a_bug_exits_0_and_pages(tmp_path, monkeypatch):
    src, state, sent = main_env(tmp_path, monkeypatch)
    (state / "money_seed.json").parent.mkdir(parents=True, exist_ok=True)
    (state / publish.PUBLISH_ON).touch()
    monkeypatch.delenv("DASHBOARD_INGEST_SECRET")
    assert publish.main(["--src", str(src), "--state", str(state)]) == 0 and sent == []
    alarms = json.loads((state / "alarms.json").read_text())
    assert alarms["publish"]["on"] and alarms["publish"]["paged"]

    def boom(*_a: Any, **_k: Any) -> int:
        raise ValueError("a response body")
    monkeypatch.setattr(publish, "run", boom)
    (state / "alarms.json").unlink()
    assert publish.main(["--src", str(src), "--state", str(state)]) == 0
    assert json.loads((state / "alarms.json").read_text())["publish"]["on"]


def test_the_watch_pages_once_when_the_pull_stops_reading(tmp_path):
    key, status, state, pages = tmp_path / "webull.env", tmp_path / "status.json", tmp_path / "var", Pages()
    tue = dt.datetime(2026, 11, 17, 15, 0, tzinfo=dt.UTC)                   # 10:00 New York, a session day
    assert publish.watch(pages, tue, state=state, status_path=status, key=key) is None   # no key: nothing to watch
    key.write_text("x")

    def at(now: dt.datetime, last_ok: dt.datetime) -> str | None:
        status.write_text(json.dumps({"state": "ok", "last_ok": last_ok.isoformat()}))
        return publish.watch(pages, now, state=state, status_path=status, key=key)
    assert at(tue, tue - dt.timedelta(minutes=20)) is None
    assert at(tue + dt.timedelta(minutes=15), tue - dt.timedelta(minutes=20)) == "start"
    assert at(tue + dt.timedelta(minutes=20), tue - dt.timedelta(minutes=20)) is None
    assert at(tue + dt.timedelta(minutes=25), tue + dt.timedelta(minutes=24)) == "clear"
    sat = dt.datetime(2026, 11, 21, 15, 0, tzinfo=dt.UTC)                   # outside the session: 26 hours
    assert at(sat, sat - dt.timedelta(hours=25)) is None and at(sat, sat - dt.timedelta(hours=27)) == "start"
    assert [p[1] for p in pages.sent] == ["webull:stale"] * 3
    assert publish.in_session(tue) and not publish.in_session(sat)
    assert not publish.in_session(dt.datetime(2026, 11, 27, 18, 30, tzinfo=dt.UTC))   # 13:30 on a half day


def test_the_dashboard_job_runs_the_watch_and_never_fails_over_it(monkeypatch, capsys):
    from wt.ops import publish as ops_publish

    def boom() -> str | None:
        raise RuntimeError("no")
    monkeypatch.setattr(publish, "watch", boom)
    ops_publish.webull_watch()
    assert "webull watch: could not run (RuntimeError)" in capsys.readouterr().out
    assert "webull_watch()" in (ROOT / "src" / "wt" / "ops" / "publish.py").read_text()


def test_the_stage_is_root_only_until_the_hash_matches_and_root_refuses_test_mode():
    sh = CODE.read_text()
    assert 'mkdir -m 0700 "$stage/wt" "$stage/wt/webull"' in sh and "chmod 0600" in sh
    match = sh.index('if [[ "$got" != "$want" ]]')
    assert sh.index("chmod 0755") > match and sh.index("chmod 0644") > match
    assert sh.index("chmod 0755") < sh.index('"${check[@]}" -I -S -B')     # readable for the import check, then swap
    assert '[[ $EUID -ne 0 ]] || { echo "test mode is refused as root" >&2; exit 2; }' in sh


def test_dotfiles_are_neither_copied_nor_hashed(tmp_path):
    src = source(tmp_path)
    (src / ".sneaky.py").write_text("print('not reviewed')")
    want = treehash.tree_hash(src)
    assert want == treehash.tree_hash(PKG)
    assert code(tmp_path, "install", str(src), want or "").returncode == 0
    assert not (tmp_path / "opt" / "wt" / "webull" / ".sneaky.py").exists() and installed(tmp_path) == want


def test_a_full_disk_never_fails_the_pull(tmp_path, monkeypatch):
    real = pull.write_json

    def full(path: Path, data: Any) -> None:
        if path.name == "status.json":
            raise OSError(28, "No space left on device")
        real(path, data)
    monkeypatch.setattr(pull, "write_json", full)
    for opener in (Raiser(TimeoutError()), Answer(403, b"{}")):
        creds = tmp_path / "creds"
        creds.write_text("WEBULL_APP_KEY=k123\nWEBULL_APP_SECRET=sec789-very-secret\n")
        TokenStore(tmp_path / "token.json").save({"token": "t", "status": "NORMAL"})
        monkeypatch.setattr(pull, "ReadOnlyClient", lambda c, t, log, o=opener: ReadOnlyClient(
            c, t, opener=o, clock=lambda: 1_800_000_000.0, sleep=lambda s: None, log=log))
        assert pull.main(["--state", str(tmp_path), "--creds", str(creds)]) == 0


def test_the_watch_stays_quiet_while_a_token_awaits_approval(tmp_path):
    key, status, pages = tmp_path / "webull.env", tmp_path / "status.json", Pages()
    key.write_text("x")
    tue = dt.datetime(2026, 11, 17, 15, 0, tzinfo=dt.UTC)
    status.write_text(json.dumps({"state": "approval", "last_ok": (tue - dt.timedelta(hours=3)).isoformat()}))
    assert publish.watch(pages, tue, state=tmp_path / "var", status_path=status, key=key) is None and pages.sent == []


def test_a_day_whose_working_order_vanished_is_read_again_only_a_few_times(tmp_path, capsys):
    day = dt.date(2026, 11, 10)
    g = group("7", "BUY", 2.5, "2026-11-10T15:00:00Z")
    g["orders"][0].update(status="SUBMITTED", filled_quantity="0")
    fake = FakeClient({day: [g]})
    pull.save_day(fake, "A", tmp_path, day)                                 # type: ignore[arg-type]
    assert pull.working_days(tmp_path) == [day]
    fake.by_day = {}                                                        # Webull stops returning it
    stats: dict[str, int] = {}
    for n in range(pull.VANISHED_READS):
        pull.save_day(fake, "A", tmp_path, day, stats)                      # type: ignore[arg-type]
        assert (pull.working_days(tmp_path) == [day]) == (n < pull.VANISHED_READS - 1)
    assert stats["vanished_dropped"] == 1 and json.loads((tmp_path / "vanished.json").read_text()) == {}
    saved = json.loads((tmp_path / "orders" / "2026-11-10.json").read_text())
    assert [o["order_id"] for gg in saved for o in gg["orders"]] == ["7"]   # the order itself is kept
