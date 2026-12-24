"""Second factor: security keys (WebAuthn), recovery codes, the mandatory setting, reset.

``SoftKey`` plays browser and key: it signs like a real one, so the server's checks run
against genuine and tampered answers.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sys

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fido2 import cbor
from fido2.cose import ES256
from fido2.utils import websafe_decode, websafe_encode
from sqlalchemy import select

import test_web
from conftest import PASSWORD, make_user
from oslo import twofactor, usercli
from oslo.models import ConfigChange, RecoveryCode, User
from oslo.twofactor import ChallengeStore
from oslo.users import SESSION_COOKIE, UserError

pytestmark = pytest.mark.anyio

settings, app = test_web.settings, test_web.app
HEADERS = {"X-OSLO-Request": "1"}
ORIGIN = "http://localhost:8000"


class SoftKey:
    def __init__(self) -> None:
        self.ident = os.urandom(32)
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.counter = 0

    def _data(self, rp_id: str, flags: int, extra: bytes = b"") -> bytes:
        self.counter += 1
        head = hashlib.sha256(rp_id.encode()).digest() + bytes([flags])
        return head + self.counter.to_bytes(4, "big") + extra

    @staticmethod
    def _client(kind: str, challenge: str, origin: str, **extra) -> bytes:
        data = {"type": kind, "challenge": challenge, "origin": origin, "crossOrigin": False}
        return json.dumps(data | extra).encode()

    def create(self, options: dict, origin: str = ORIGIN) -> dict:
        public = cbor.encode(dict(ES256.from_cryptography_key(self.private.public_key())))
        attested = bytes(16) + len(self.ident).to_bytes(2, "big") + self.ident + public
        data = self._data(options["rp"]["id"], 0x41, attested)
        attestation = cbor.encode({"fmt": "none", "attStmt": {}, "authData": data})
        client = self._client("webauthn.create", options["challenge"], origin)
        return self._answer(clientDataJSON=client, attestationObject=attestation)

    def get(self, options: dict, origin: str = ORIGIN, rp_id: str | None = None, **extra) -> dict:
        data = self._data(rp_id or options["rpId"], 0x01)
        client = self._client("webauthn.get", options["challenge"], origin, **extra)
        signature = self.private.sign(
            data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256())
        )
        return self._answer(clientDataJSON=client, authenticatorData=data, signature=signature)

    def _answer(self, **response: bytes) -> dict:
        ident = websafe_encode(self.ident)
        encoded = {name: websafe_encode(value) for name, value in response.items()}
        return {"id": ident, "rawId": ident, "type": "public-key", "response": encoded}


def new_browser(app, base_url: str = ORIGIN) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=base_url, headers=HEADERS
    )


@pytest.fixture
async def browser(app):
    await make_user(app)
    async with new_browser(app) as client:
        await password_step(client)
        yield client


async def password_step(client, username: str = "admin", password: str = PASSWORD):
    return await client.post("/login", data={"username": username, "password": password})


async def key_page(client) -> tuple[str, dict]:
    page = await client.get("/login/key")
    assert page.status_code == 200, page.text
    source = re.search(r'id="key-options">(.*?)</script>', page.text, re.S).group(1)
    ident = re.search(r'name="challenge" value="([^"]+)"', page.text).group(1)
    return ident, json.loads(source)["options"]


async def key_step(client, key: SoftKey, **changes) -> httpx.Response:
    ident, options = await key_page(client)
    credential = json.dumps(key.get(options, **changes))
    return await client.post("/login/key", data={"challenge": ident, "credential": credential})


async def confirmation(client, key: SoftKey, password: str = PASSWORD) -> dict:
    answer = (await client.post("/api/me/second-factor/challenge")).json()
    credential = key.get(answer["options"])
    return {"password": password, "challenge_id": answer["id"], "credential": credential}


async def add_key(client, name: str = "blue", confirm: dict | None = None, **changes):
    """Register a new key; returns it and the response."""
    key = SoftKey()
    begun = await client.post(
        "/api/me/security-keys/options", json=confirm or {"password": PASSWORD}
    )
    assert begun.status_code == 200, begun.text
    body = begun.json()
    credential = key.create(body["options"], **changes)
    added = await client.post(
        "/api/me/security-keys",
        json={"challenge_id": body["id"], "name": name, "credential": credential},
    )
    return key, added


def code_of(response: httpx.Response) -> str:
    return response.json()["detail"]["code"]


def error_of(response: httpx.Response) -> str | None:
    assert response.status_code == 303, response.text
    return httpx.URL(response.headers["location"]).params.get("error")


async def test_first_key_and_sign_in(app, browser):
    async with new_browser(app) as elsewhere:
        await password_step(elsewhere)
        key, added = await add_key(browser)
        assert added.status_code == 201, added.text
        codes = added.json()["recovery_codes"]
        assert len(codes) == len(set(codes)) == 10
        # Other sessions, signed in with the password only, have ended; this one goes on.
        assert (await elsewhere.get("/api/me")).status_code == 401
    state = (await browser.get("/api/me/second-factor")).json()
    assert [k["name"] for k in state["keys"]] == ["blue"]
    assert state["recovery_codes_left"] == 10 and state["host"] == "localhost"
    async with app.state.session_factory() as session:
        hashes_ = list(await session.scalars(select(RecoveryCode.code_hash)))
        assert not set(codes) & set(hashes_)

    async with new_browser(app) as client:
        first = await password_step(client)
        assert first.headers["location"] == "/login/key"
        # The right password alone opens nothing.
        assert SESSION_COOKIE not in client.cookies
        assert (await client.get("/api/me")).status_code == 401
        assert (await client.get("/")).headers["location"] == "/login"
        done = await key_step(client, key)
        assert done.headers["location"] == "/"
        assert (await client.get("/api/me")).json()["key_count"] == 1
        assert twofactor.PENDING_COOKIE not in client.cookies


async def test_the_page_to_open_survives_the_second_step(app, browser):
    key, _ = await add_key(browser)
    async with new_browser(app) as client:
        form = {"username": "admin", "password": PASSWORD, "next": "/landscape"}
        first = await client.post("/login", data=form)
        assert first.headers["location"] == "/login/key?next=%2Flandscape"
        ident, options = await key_page(client)
        answer = {"challenge": ident, "credential": json.dumps(key.get(options))}
        done = await client.post("/login/key", data=answer | {"next": "/landscape"})
        assert done.headers["location"] == "/landscape"
        await password_step(client)
        ident, options = await key_page(client)
        answer = {"challenge": ident, "credential": json.dumps(key.get(options))}
        evil = await client.post("/login/key", data=answer | {"next": "//evil.example"})
        assert evil.headers["location"] == "/"


@pytest.mark.parametrize(
    "changes",
    [
        {"origin": "https://evil.example"},
        {"origin": "http://localhost:9999"},
        {"origin": "https://localhost:8000"},
        {"rp_id": "evil.example"},
        {"crossOrigin": True},
    ],
)
async def test_answers_for_another_site_are_rejected(app, browser, changes):
    key, _ = await add_key(browser)
    async with new_browser(app) as client:
        await password_step(client)
        assert error_of(await key_step(client, key, **changes)) == "key_invalid"
        assert SESSION_COOKIE not in client.cookies


async def test_wrong_key_replay_and_copied_key(app, browser):
    key, _ = await add_key(browser)
    async with new_browser(app) as client:
        await password_step(client)
        assert error_of(await key_step(client, SoftKey())) == "key_invalid"
        # A stranger's signature under the right credential id.
        forged = SoftKey()
        forged.ident, forged.counter = key.ident, 50
        assert error_of(await key_step(client, forged)) == "key_invalid"
        for broken in ("", "[]", "{}", "no json", '{"rawId": 5}'):
            ident, _ = await key_page(client)
            data = {"challenge": ident, "credential": broken}
            if broken == "no json":  # the fifth failure locks the account
                assert error_of(await client.post("/login/key", data=data)) == "account_locked"
                break
            assert error_of(await client.post("/login/key", data=data)) == "key_invalid"


async def test_challenge_works_once(app, browser):
    key, _ = await add_key(browser)
    async with new_browser(app) as client:
        await password_step(client)
        ident, options = await key_page(client)
        data = {"challenge": ident, "credential": json.dumps(key.get(options))}
        assert (await client.post("/login/key", data=data)).headers["location"] == "/"
        await password_step(client)
        assert error_of(await client.post("/login/key", data=data)) == "key_expired"
        # Signed counter not higher than the last one: may be a copy of the key.
        key.counter = 0
        assert error_of(await key_step(client, key)) == "key_invalid"


async def test_challenges_belong_to_user_and_purpose_and_expire(clock):
    store = ChallengeStore(clock)
    for wrong in ((2, "login"), (1, "confirm")):
        ident = store.add(1, "login", {})
        with pytest.raises(UserError):
            store.take(ident, *wrong)
        with pytest.raises(UserError):  # used up by the failed attempt
            store.take(ident, 1, "login")
    ident = store.add(1, "login", {"a": 1})
    assert store.take(ident, 1, "login") == {"a": 1}
    ident = store.add(1, "login", {})
    clock.advance(twofactor.CHALLENGE_SECONDS)
    with pytest.raises(UserError):
        store.take(ident, 1, "login")
    for _ in range(store.LIMIT + 5):
        store.add(1, "login", {})
    assert len(store._open) == store.LIMIT


async def test_confirm_challenge_does_not_sign_in(app, browser):
    """A challenge made for a change in the account cannot complete a sign-in."""
    key, _ = await add_key(browser)
    given = await confirmation(browser, key)
    async with new_browser(app) as client:
        await password_step(client)
        data = {"challenge": given["challenge_id"], "credential": json.dumps(given["credential"])}
        assert error_of(await client.post("/login/key", data=data)) == "key_expired"


async def test_recovery_codes(app, browser):
    key, added = await add_key(browser)
    codes = added.json()["recovery_codes"]
    async with new_browser(app) as client:
        await password_step(client)
        # Written differently: spaces and capitals do not matter.
        typed = codes[0].upper().replace("-", " ")
        assert (await client.post("/login/key", data={"code": typed})).headers["location"] == "/"
        assert (await client.get("/api/me/second-factor")).json()["recovery_codes_left"] == 9
        await password_step(client)
        again = await client.post("/login/key", data={"code": codes[0]})
        assert error_of(again) == "code_invalid"
        await client.post("/login/key", data={"code": codes[1]})

        # New codes replace the old ones.
        renewed = await client.post("/api/me/recovery-codes", json=await confirmation(client, key))
        assert len(renewed.json()["recovery_codes"]) == 10
        await password_step(client)
        old = await client.post("/login/key", data={"code": codes[2]})
        assert error_of(old) == "code_invalid"


async def test_wrong_codes_lock_the_account(app, browser):
    """The right password in between does not reset the counter."""
    key, _ = await add_key(browser)
    async with new_browser(app) as client:
        for _ in range(5):
            assert (await password_step(client)).status_code == 303
            wrong = await client.post("/login/key", data={"code": "aaaa-aaaa-aaaa-aaaa"})
            assert error_of(wrong) == "code_invalid"
        assert (await password_step(client)).status_code == 401
        assert error_of(await key_step(client, key)) == "account_locked"


async def test_second_step_needs_the_first(app, browser):
    await add_key(browser)
    async with new_browser(app) as client:
        assert (await client.get("/login/key")).headers["location"] == "/login"
        assert error_of(await client.post("/login/key", data={"code": "x"})) == "login_expired"
        client.cookies.set(twofactor.PENDING_COOKIE, "1.1.99999999999.abc", path="/login")
        assert (await client.get("/login/key")).headers["location"] == "/login"
    # The pending cookie is no session and the other way round.
    session_value = browser.cookies[SESSION_COOKIE]
    async with new_browser(app) as client:
        client.cookies.set(twofactor.PENDING_COOKIE, session_value, path="/login")
        assert (await client.get("/login/key")).headers["location"] == "/login"
        client.cookies.clear()
        await password_step(client)
        client.cookies.set(SESSION_COOKIE, client.cookies[twofactor.PENDING_COOKIE])
        assert (await client.get("/api/me")).status_code == 401


async def test_changes_must_be_confirmed(app, browser):
    options = "/api/me/security-keys/options"
    wrong = await browser.post(options, json={"password": "wrong"})
    assert wrong.status_code == 403 and code_of(wrong) == "password_wrong"
    key, added = await add_key(browser)
    first_id = added.json()["key"]["id"]
    # With a key, the password alone is not enough.
    for path in (options, f"/api/me/security-keys/{first_id}/remove", "/api/me/recovery-codes"):
        only_password = await browser.post(path, json={"password": PASSWORD})
        assert code_of(only_password) == "key_needed", path
        given = await confirmation(browser, key, password="wrong")
        assert code_of(await browser.post(path, json=given)) == "password_wrong", path
        await browser.post("/api/me/recovery-codes", json=await confirmation(browser, key))

    second, added = await add_key(browser, "spare", await confirmation(browser, key))
    assert added.status_code == 201 and added.json()["recovery_codes"] is None
    # The second key confirms removing the first, e.g. a lost one.
    given = await confirmation(browser, second)
    removed = await browser.post(f"/api/me/security-keys/{first_id}/remove", json=given)
    assert removed.status_code == 204, removed.text
    state = (await browser.get("/api/me/second-factor")).json()
    assert [k["name"] for k in state["keys"]] == ["spare"] and state["recovery_codes_left"] == 10

    given = await confirmation(browser, second)
    last_id = state["keys"][0]["id"]
    assert (
        await browser.post(f"/api/me/security-keys/{last_id}/remove", json=given)
    ).status_code == 204
    state = (await browser.get("/api/me/second-factor")).json()
    assert state["keys"] == [] and state["recovery_codes_left"] == 0
    async with new_browser(app) as client:
        assert (await password_step(client)).headers["location"] == "/"


async def test_failed_confirmations_lock(app, browser):
    for _ in range(5):
        await browser.post("/api/me/security-keys/options", json={"password": "wrong"})
    right = await browser.post("/api/me/security-keys/options", json={"password": PASSWORD})
    assert code_of(right) == "account_locked"


async def test_registration_is_checked(app, browser):
    _, foreign = await add_key(browser, origin="https://evil.example")
    assert code_of(foreign) == "key_invalid"
    made_up = {"challenge_id": "x", "name": "blue", "credential": {}}
    assert code_of(await browser.post("/api/me/security-keys", json=made_up)) == "key_expired"
    key, _ = await add_key(browser)
    # The same key again (a browser would refuse already).
    begun = await browser.post(
        "/api/me/security-keys/options", json=await confirmation(browser, key)
    )
    options = begun.json()["options"]
    assert websafe_decode(options["excludeCredentials"][0]["id"]) == key.ident
    body = {"challenge_id": begun.json()["id"], "name": "twice"}
    twice = await browser.post(
        "/api/me/security-keys", json=body | {"credential": key.create(options)}
    )
    assert twice.status_code == 409 and code_of(twice) == "key_known"


async def test_keys_of_others_and_tokens(app, browser):
    key, added = await add_key(browser)
    key_id = added.json()["key"]["id"]
    token = await make_user(app, "eve", "admin")
    async with new_browser(app) as client:
        await password_step(client, "eve")
        body = {"password": PASSWORD}
        other = await client.post(f"/api/me/security-keys/{key_id}/remove", json=body)
        assert other.status_code == 404
        # An API token cannot manage keys, but works without a second factor.
        client.cookies.clear()
        client.headers["Authorization"] = f"Bearer {token}"
        assert (await client.get("/api/me")).status_code == 200
        begun = await client.post("/api/me/security-keys/options", json=body)
        assert begun.status_code == 403


async def test_new_tokens_need_the_key(app, browser):
    body = {"name": "script"}
    assert (await browser.post("/api/me/tokens", json=body)).status_code == 201
    key, added = await add_key(browser)
    without = await browser.post("/api/me/tokens", json=body)
    assert without.status_code == 403 and code_of(without) == "key_needed"
    given = await confirmation(browser, key)
    del given["password"]
    created = await browser.post("/api/me/tokens", json=body | {"confirmation": given})
    assert created.status_code == 201, created.text
    code = {"recovery_code": added.json()["recovery_codes"][0]}
    created = await browser.post("/api/me/tokens", json=body | {"confirmation": code})
    assert created.status_code == 201


@pytest.mark.parametrize(
    ("base_url", "problem"),
    [
        ("http://oslo.example:8000", "insecure"),
        ("https://192.0.2.10", "ip"),
        ("http://127.0.0.1:8000", "ip"),
        ("https://oslo.example", None),
        ("http://localhost:8000", None),
    ],
)
async def test_where_keys_work(app, base_url, problem):
    await make_user(app)
    async with new_browser(app, base_url) as client:
        await password_step(client)
        assert (await client.get("/api/me/second-factor")).json()["problem"] == problem
        begun = await client.post("/api/me/security-keys/options", json={"password": PASSWORD})
        if problem:
            assert code_of(begun) == f"key_site_{problem}"
        else:
            assert begun.json()["options"]["rp"]["id"] == httpx.URL(base_url).host


async def test_another_host_name_leaves_only_the_codes(app, browser):
    _, added = await add_key(browser)
    async with new_browser(app, "https://oslo.example") as client:
        await password_step(client)
        page = await client.get("/login/key")
        assert "None of your security keys" in page.text and "key-options" not in page.text
        code = added.json()["recovery_codes"][0]
        done = await client.post("/login/key", data={"code": code})
        assert done.headers["location"] == "/"
        assert "Secure" in done.headers["set-cookie"]


async def test_mandatory_for_admins(app, browser):
    key, _ = await add_key(browser)
    policy = "/api/second-factor-policy"
    # Signed in with the password only: nobody can lock everyone out with an untested key.
    early = await browser.put(policy, json={"policy": "admins"})
    assert early.status_code == 409 and code_of(early) == "policy_needs_key"
    await password_step(browser)
    await key_step(browser, key)
    assert (await browser.put(policy, json={"policy": "admins"})).json() == {
        "policy": "admins",
        "signed_in_with_key": True,
    }
    given = await confirmation(browser, key)
    last = await browser.post("/api/me/security-keys/1/remove", json=given)
    assert last.status_code == 409 and code_of(last) == "key_last"

    await make_user(app, "olga", "operator")
    await make_user(app, "anna", "admin")
    async with new_browser(app) as client:
        assert (await password_step(client, "olga")).headers["location"] == "/"
        assert (await client.get("/api/landscape")).status_code == 200
        assert (await client.get(policy)).status_code == 403

    async with new_browser(app) as client:
        await password_step(client, "anna")
        # Only setting up a key is possible now.
        for path in ("/", "/account", "/administration/users"):
            assert (await client.get(path)).headers["location"] == "/account/second-factor"
        assert (await client.get("/api/landscape")).status_code == 403
        assert (await client.post("/api/me/tokens", json={"name": "x"})).status_code == 403
        assert (await client.put(policy, json={"policy": "optional"})).status_code == 403
        page = await client.get("/account/second-factor")
        assert '"page": "second_factor"' in page.text
        anna, added = await add_key(client)
        assert added.status_code == 201
        assert (await client.get("/api/landscape")).status_code == 200
        assert (await client.get("/")).status_code == 200


async def test_mandatory_for_all_and_start_password(app, browser):
    key, _ = await add_key(browser)
    await password_step(browser)
    await key_step(browser, key)
    await make_user(app, "vera", "viewer")
    async with new_browser(app) as running:
        await password_step(running, "vera")
        await browser.put("/api/second-factor-policy", json={"policy": "all"})
        # A session from before goes on until the next sign-in.
        assert (await running.get("/api/landscape")).status_code == 200

    new_user = {"username": "nora", "role": "viewer", "password": PASSWORD}
    assert (await browser.post("/api/users", json=new_user)).status_code == 201
    async with new_browser(app) as client:
        first = await password_step(client, "nora")
        assert first.headers["location"] == "/account/password"
        changed = PASSWORD + " new"
        form = {"current": PASSWORD, "password": changed, "password_repeat": changed}
        await client.post("/account/password", data=form)
        assert (await client.get("/account")).headers["location"] == "/account/second-factor"
        # Relaxed again: the session is free.
        await browser.put("/api/second-factor-policy", json={"policy": "optional"})
        assert (await client.get("/account")).status_code == 200


async def test_changing_the_password_keeps_the_key_session(app, browser):
    key, _ = await add_key(browser)
    await password_step(browser)
    await key_step(browser, key)
    changed = PASSWORD + " new"
    form = {"current": PASSWORD, "password": changed, "password_repeat": changed}
    await browser.post("/account/password", data=form)
    state = (await browser.get("/api/second-factor-policy")).json()
    assert state["signed_in_with_key"]


async def test_admin_resets_a_lost_key(app, browser):
    await make_user(app, "olga", "operator")
    async with new_browser(app) as client:
        await password_step(client, "olga")
        await add_key(client, "green")
        users = {u["username"]: u for u in (await browser.get("/api/users")).json()}
        assert users["olga"]["key_count"] == 1 and users["admin"]["key_count"] == 0
        own = await browser.delete(f"/api/users/{users['admin']['id']}/security-keys")
        assert own.status_code == 409
        path = f"/api/users/{users['olga']['id']}/security-keys"
        assert (await client.delete(path)).status_code == 403
        assert (await browser.delete(path)).status_code == 204
        assert (await client.get("/api/me")).status_code == 401
        assert (await password_step(client, "olga")).headers["location"] == "/"
    log = (await browser.get("/api/config-changes?object_type=user")).json()
    entries = [(e["username"], e["object_name"], e["changes"]) for e in log]
    assert ("admin", "olga", {"security_keys": ["green", None]}) in entries
    assert ("olga", "olga", {"security_keys": [None, "green"]}) in entries


async def test_policy_change_is_logged(app, browser):
    key, _ = await add_key(browser)
    await password_step(browser)
    await key_step(browser, key)
    await browser.put("/api/second-factor-policy", json={"policy": "all"})
    log = (await browser.get("/api/config-changes?object_type=platform")).json()
    assert log[0]["object_name"] == "security.second_factor"
    assert log[0]["changes"]["value"][1] == "all"


async def test_emergency_exit_on_the_server(app, browser, settings, monkeypatch, capsys):
    key, _ = await add_key(browser)
    await password_step(browser)
    await key_step(browser, key)
    await browser.put("/api/second-factor-policy", json={"policy": "all"})

    def run(*args: str) -> None:
        monkeypatch.setenv("OSLO_DATABASE_URL", settings.database_url)
        monkeypatch.setattr(sys, "argv", ["oslo-user", "reset-2fa", *args])
        usercli.main()

    with pytest.raises(SystemExit):
        await asyncio.to_thread(run, "nobody")
    await asyncio.to_thread(run, "admin")
    assert "1 security keys" in capsys.readouterr().out
    async with new_browser(app) as client:
        await password_step(client)
        assert (await client.get("/")).headers["location"] == "/account/second-factor"
        await asyncio.to_thread(run, "admin", "--make-optional")
        assert (await client.get("/")).status_code == 200
    async with app.state.session_factory() as session:
        rows = await session.scalars(
            select(ConfigChange).where(ConfigChange.username == "oslo-user")
        )
        assert {row.object_type for row in rows} == {"user", "platform"}
        assert (await session.scalar(select(User))).username == "admin"
