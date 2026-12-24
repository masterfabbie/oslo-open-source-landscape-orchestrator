"""Second factor for the browser sign-in: FIDO2 security keys (WebAuthn) and recovery codes.

The password comes first, then the key (touch only, no PIN); only then does the browser get a
session. Keys are bound to the host name under which OSLO was opened when they were
registered. Browsers offer WebAuthn only over HTTPS with a trusted certificate, or on
localhost, and never for IP addresses. API tokens work without a second factor.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fido2.server import Fido2Server, reject_cross_origin
from fido2.utils import websafe_decode, websafe_encode
from fido2.webauthn import (
    AttestedCredentialData,
    AuthenticationResponse,
    PublicKeyCredentialDescriptor,
    PublicKeyCredentialHint,
    PublicKeyCredentialRpEntity,
    PublicKeyCredentialType,
    PublicKeyCredentialUserEntity,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from . import config_log
from .models import PlatformSetting, RecoveryCode, SecurityKey, User
from .users import Factor, Role, UserError, is_locked, login_failed, verify_password

POLICY_KEY = "security.second_factor"
CODE_COUNT = 10
MAX_KEYS = 20
# Time to touch the key, and from the password to the end of the second step.
CHALLENGE_SECONDS = 5 * 60
PENDING_SECONDS = 10 * 60
# Cookie between the password and the key; it is no session and only opens the second step.
PENDING_COOKIE = "oslo_login"

# ES256, EdDSA and RS256: what security keys use.
ALGORITHMS = (-7, -8, -257)
# Without letters and digits that are easily mixed up (i, l, o, 0, 1).
_CODE_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
_CODE_GROUPS, _CODE_GROUP_LENGTH = 4, 4


class Policy(StrEnum):
    """For whom a second factor is mandatory."""

    OPTIONAL = "optional"
    ADMINS = "admins"
    ALL = "all"


_STRICTNESS = (Policy.OPTIONAL, Policy.ADMINS, Policy.ALL)


# --- where OSLO was opened ----------------------------------------------------------------


@dataclass(frozen=True)
class Site:
    """The address in the browser: keys belong to its host name."""

    origin: str
    host: str
    # Why the browser cannot use security keys here: "ip", "insecure" or None.
    problem: str | None


def site_of(request: Request) -> Site:
    url = request.url
    host = (url.hostname or "").lower()
    default = {"http": 80, "https": 443}.get(url.scheme)
    port = f":{url.port}" if url.port and url.port != default else ""
    problem = None
    try:
        ipaddress.ip_address(host)
        problem = "ip"
    except ValueError:
        if url.scheme != "https" and host != "localhost" and not host.endswith(".localhost"):
            problem = "insecure"
    return Site(f"{url.scheme}://{host}{port}", host, problem)


def _server(site: Site) -> Fido2Server:
    return Fido2Server(
        PublicKeyCredentialRpEntity(name="OSLO", id=site.host),
        # Exactly this address, not another port or a subdomain.
        verify_origin=lambda origin: origin.lower() == site.origin,
        verify_top_origin=reject_cross_origin,
        timeout=CHALLENGE_SECONDS * 1000,
        allowed_algorithms=ALGORITHMS,
    )


# --- challenges ---------------------------------------------------------------------------


class ChallengeStore:
    """Open challenges in memory: each is used once, for one user and purpose, and expires
    after a few minutes. A restart of the server drops them; the user tries again."""

    LIMIT = 1000

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._open: dict[str, tuple[float, int, str, dict[str, Any]]] = {}

    def add(self, user_id: int, purpose: str, state: dict[str, Any]) -> str:
        now = self.clock()
        self._open = {k: v for k, v in self._open.items() if v[0] > now}
        while len(self._open) >= self.LIMIT:
            self._open.pop(next(iter(self._open)))
        ident = secrets.token_urlsafe(24)
        self._open[ident] = (now + CHALLENGE_SECONDS, user_id, purpose, state)
        return ident

    def take(self, ident: str, user_id: int, purpose: str) -> dict[str, Any]:
        found = self._open.pop(ident, None)
        if found is None or found[0] <= self.clock() or found[1:3] != (user_id, purpose):
            raise UserError("key_expired", "The request to use the key has expired; try again")
        return found[3]


# --- between password and key -------------------------------------------------------------


def _pending_signature(secret_key: str, payload: str) -> str:
    key = hmac.new(secret_key.encode(), b"oslo-pending-login", hashlib.sha256).digest()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def create_pending(secret_key: str, user: User, now: float | None = None) -> str:
    """Cookie value after the right password of a user who has a security key."""
    expires = int((time.time() if now is None else now) + PENDING_SECONDS)
    payload = f"{user.id}.{user.session_epoch}.{expires}"
    return f"{payload}.{_pending_signature(secret_key, payload)}"


async def pending_user(
    session: AsyncSession, secret_key: str, value: str | None, now: float | None = None
) -> User | None:
    payload, _, signature = (value or "").rpartition(".")
    parts = payload.split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return None
    expected = _pending_signature(secret_key, payload)
    if not hmac.compare_digest(signature.encode(), expected.encode()):
        return None
    user_id, epoch, expires = (int(part) for part in parts)
    if expires < (time.time() if now is None else now):
        return None
    user = await session.get(User, user_id)
    if user is None or not user.active or user.session_epoch != epoch:
        return None
    return user


# --- security keys ------------------------------------------------------------------------


async def keys_of(session: AsyncSession, user: User) -> list[SecurityKey]:
    query = select(SecurityKey).where(SecurityKey.user_id == user.id).order_by(SecurityKey.id)
    return list(await session.scalars(query))


async def count_keys(session: AsyncSession, users: list[User]) -> None:
    """Fill in ``key_count`` of the users."""
    query = select(SecurityKey.user_id, func.count()).group_by(SecurityKey.user_id)
    counts = {user_id: count for user_id, count in await session.execute(query)}
    for user in users:
        user.key_count = counts.get(user.id, 0)


def _credential(key: SecurityKey) -> AttestedCredentialData:
    return AttestedCredentialData(websafe_decode(key.credential))


def _descriptor(key: SecurityKey) -> PublicKeyCredentialDescriptor:
    return PublicKeyCredentialDescriptor(
        type=PublicKeyCredentialType.PUBLIC_KEY,
        id=_credential(key).credential_id,
        transports=key.transports.split(",") if key.transports else None,
    )


def _check_site(site: Site) -> None:
    if site.problem:
        raise UserError(
            f"key_site_{site.problem}",
            "Security keys need HTTPS (or http://localhost) and a host name, not an IP address",
        )


async def begin_authentication(
    session: AsyncSession, store: ChallengeStore, site: Site, user: User, purpose: str
) -> dict[str, Any]:
    """Challenge for one of the user's keys: its id and the options for the browser."""
    _check_site(site)
    keys = [key for key in await keys_of(session, user) if key.rp_id == site.host]
    if not keys:
        raise UserError("key_other_host", "No key of this user is registered for this host name")
    options, state = _server(site).authenticate_begin(
        [_descriptor(key) for key in keys],
        user_verification=UserVerificationRequirement.DISCOURAGED,
    )
    return {"id": store.add(user.id, purpose, state), "options": dict(options)["publicKey"]}


async def verify_key(
    session: AsyncSession,
    store: ChallengeStore,
    site: Site,
    user: User,
    purpose: str,
    challenge_id: str,
    response: object,
) -> SecurityKey:
    """The key that signed the challenge. The caller counts failures and commits."""
    state = store.take(challenge_id, user.id, purpose)
    keys = {
        _credential(key).credential_id: key
        for key in await keys_of(session, user)
        if key.rp_id == site.host
    }
    invalid = UserError("key_invalid", "The security key was not accepted")
    try:
        if not isinstance(response, dict):
            raise ValueError("No response of a key")
        used = _server(site).authenticate_complete(
            state, [_credential(key) for key in keys.values()], response
        )
        counter = AuthenticationResponse.from_dict(response).response.authenticator_data.counter
    except Exception as exc:  # the library raises many types for malformed input
        raise invalid from exc
    key = keys[used.credential_id]
    if (counter or key.sign_count) and counter <= key.sign_count:
        # The counter of a genuine key only grows: this may be a copy.
        raise invalid
    key.sign_count = counter
    key.last_used_at = datetime.now(UTC)
    return key


async def begin_registration(
    session: AsyncSession, store: ChallengeStore, site: Site, user: User
) -> dict[str, Any]:
    """Options for the browser to create a credential on a new key."""
    _check_site(site)
    keys = await keys_of(session, user)
    if len(keys) >= MAX_KEYS:
        raise UserError("key_limit", f"At most {MAX_KEYS} security keys")
    options, state = _server(site).register_begin(
        PublicKeyCredentialUserEntity(
            id=str(user.id).encode(), name=user.username, display_name=user.label
        ),
        # The browser refuses a key that is registered already.
        credentials=[_descriptor(key) for key in keys if key.rp_id == site.host],
        resident_key_requirement=ResidentKeyRequirement.DISCOURAGED,
        user_verification=UserVerificationRequirement.DISCOURAGED,
        hints=[PublicKeyCredentialHint.SECURITY_KEY],
    )
    return {"id": store.add(user.id, "register", state), "options": dict(options)["publicKey"]}


async def finish_registration(
    session: AsyncSession,
    store: ChallengeStore,
    site: Site,
    user: User,
    challenge_id: str,
    name: str,
    response: object,
) -> tuple[SecurityKey, list[str] | None]:
    """Store the new key; with the first one also recovery codes, returned only here. The
    first key ends the user's other sessions. The caller commits."""
    name = check_name(name)
    state = store.take(challenge_id, user.id, "register")
    keys = await keys_of(session, user)
    try:
        if not isinstance(response, dict):
            raise ValueError("No response of a key")
        data = _server(site).register_complete(state, response)
        credential = data.credential_data
        assert credential is not None
        inner = response.get("response")
        listed = inner.get("transports") if isinstance(inner, dict) else None
    except Exception as exc:  # the library raises many types for malformed input
        raise UserError("key_invalid", "The security key was not accepted") from exc
    if any(_credential(key).credential_id == credential.credential_id for key in keys):
        raise UserError("key_known", "This security key is registered already")
    known = {"usb", "nfc", "ble", "smart-card", "hybrid", "internal"}
    transports = [t for t in listed if t in known] if isinstance(listed, list) else []
    key = SecurityKey(
        user_id=user.id,
        name=name,
        rp_id=site.host,
        credential=websafe_encode(bytes(credential)),
        transports=",".join(transports),
        sign_count=data.counter,
        created_at=datetime.now(UTC),
    )
    session.add(key)
    config_log.record(session, "user", user.id, user.username, {"security_keys": [None, name]})
    codes = None
    if not keys:
        codes = await new_codes(session, user)
        user.session_epoch += 1
    await session.flush()
    return key, codes


def check_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 64:
        raise UserError("key_name", "The key needs a name of at most 64 characters")
    return name


async def remove_key(session: AsyncSession, user: User, key: SecurityKey) -> bool:
    """Remove one key and end the user's sessions; True if it was the last one, whose
    recovery codes go too. The caller commits."""
    last = len(await keys_of(session, user)) == 1
    if last and is_required(await get_policy(session), user):
        raise UserError("key_last", "A second factor is mandatory: add another key first")
    await session.delete(key)
    if last:
        await session.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    user.session_epoch += 1
    config_log.record(session, "user", user.id, user.username, {"security_keys": [key.name, None]})
    return last


async def reset(session: AsyncSession, user: User) -> int:
    """Remove all keys and codes of a user and end the sessions, e.g. after a loss; returns
    the number of keys. The caller commits."""
    keys = await keys_of(session, user)
    await session.execute(delete(SecurityKey).where(SecurityKey.user_id == user.id))
    await session.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    if keys:
        user.session_epoch += 1
        names = ", ".join(key.name for key in keys)
        config_log.record(session, "user", user.id, user.username, {"security_keys": [names, None]})
    return len(keys)


# --- recovery codes -----------------------------------------------------------------------


def _code_hash(code: str) -> str:
    plain = "".join(c for c in code.lower() if c.isalnum())
    return hashlib.sha256(plain.encode()).hexdigest()


async def new_codes(session: AsyncSession, user: User) -> list[str]:
    """Replace the recovery codes; the plain text is returned only here (about 79 bits each,
    so a plain hash is enough). The caller commits."""
    await session.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    now = datetime.now(UTC)
    codes = [
        "-".join(
            "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_GROUP_LENGTH))
            for _ in range(_CODE_GROUPS)
        )
        for _ in range(CODE_COUNT)
    ]
    session.add_all(
        RecoveryCode(user_id=user.id, code_hash=_code_hash(code), created_at=now) for code in codes
    )
    config_log.record(
        session, "user", user.id, user.username, {"recovery_codes": [None, config_log.CHANGED]}
    )
    return codes


async def codes_left(session: AsyncSession, user: User) -> int:
    query = select(func.count(RecoveryCode.id)).where(
        RecoveryCode.user_id == user.id, RecoveryCode.used_at.is_(None)
    )
    return await session.scalar(query) or 0


async def use_code(session: AsyncSession, user: User, code: str) -> None:
    """Use up a recovery code. One statement, so a code cannot be used twice at once."""
    result = await session.execute(
        update(RecoveryCode)
        .where(
            RecoveryCode.user_id == user.id,
            RecoveryCode.code_hash == _code_hash(code),
            RecoveryCode.used_at.is_(None),
        )
        .values(used_at=datetime.now(UTC))
    )
    if result.rowcount != 1:
        raise UserError("code_invalid", "Wrong or already used recovery code")


# --- confirming a change ------------------------------------------------------------------


@dataclass(frozen=True)
class Confirmation:
    """What the user shows again before a change: password, and a key or a recovery code."""

    password: str | None = None
    challenge_id: str | None = None
    credential: Any = None
    recovery_code: str | None = None


async def confirm(
    session: AsyncSession,
    store: ChallengeStore,
    site: Site,
    user: User,
    given: Confirmation,
    *,
    password: bool = True,
) -> None:
    """Check password and second factor (if the user has one) again. Failures count for the
    account lock; this commits them, so call it before changing anything."""
    if is_locked(user):
        raise UserError("account_locked", "Too many failed attempts; wait a minute")
    try:
        if password and not verify_password(given.password or "", user.password_hash):
            raise UserError("password_wrong", "The password is wrong")
        if await keys_of(session, user):
            await second_step(session, store, site, user, "confirm", given)
    except UserError as exc:
        if exc.code in COUNTED:
            login_failed(user)
        await session.commit()
        raise
    user.failed_logins = 0
    await session.commit()


# Errors that count like a wrong password.
COUNTED = frozenset({"password_wrong", "key_invalid", "code_invalid"})


async def second_step(
    session: AsyncSession,
    store: ChallengeStore,
    site: Site,
    user: User,
    purpose: str,
    given: Confirmation,
) -> Factor:
    """Check a recovery code or the answer of a key. The caller counts and commits."""
    if given.recovery_code:
        await use_code(session, user, given.recovery_code)
        return Factor.RECOVERY
    if not given.challenge_id:
        raise UserError("key_needed", "Confirm with a security key or a recovery code")
    await verify_key(session, store, site, user, purpose, given.challenge_id, given.credential)
    return Factor.KEY


def parse_credential(text: str) -> object:
    try:
        return json.loads(text)
    except ValueError:
        return None


# --- mandatory or not ---------------------------------------------------------------------


async def get_policy(session: AsyncSession) -> Policy:
    row = await session.get(PlatformSetting, POLICY_KEY)
    try:
        return Policy(row.value) if row else Policy.OPTIONAL
    except ValueError:
        # An unknown value must not switch the protection off.
        return Policy.ALL


def is_required(policy: Policy, user: User) -> bool:
    return policy == Policy.ALL or (policy == Policy.ADMINS and user.role == Role.ADMIN)


async def needs_setup(session: AsyncSession, user: User, factor: Factor | None) -> bool:
    """Whether the session may only be used to set up a security key. Not once the policy was
    relaxed; sessions from before it was made stricter go on until their next sign-in."""
    return factor == Factor.SETUP and is_required(await get_policy(session), user)


async def set_policy(session: AsyncSession, policy: Policy, factor: Factor | None) -> None:
    """``factor``: how the admin's own session was signed in, None for an API token. Making it
    stricter needs a key in use, so nobody locks everyone out with a setup that does not
    work. The caller commits."""
    current = await get_policy(session)
    if _STRICTNESS.index(policy) > _STRICTNESS.index(current) and factor != Factor.KEY:
        raise UserError("policy_needs_key", "Sign in with your own security key first")
    row = await session.get(PlatformSetting, POLICY_KEY)
    if row is None:
        session.add(PlatformSetting(key=POLICY_KEY, value=policy.value))
    else:
        row.value = policy.value
