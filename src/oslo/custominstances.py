"""Custom instances: systemd services and Docker containers on a host, defined by hand (like
custom instances in LaMa). OSLO starts, stops and reads them with the operation oslo_unit of
the OSLO operations bundle; the host decides which ones in oslo/allowed_units."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .bundles import follow_operation
from .clients.base import SoapFaultError
from .clients.hostagent import HostAgentClient, OperationFault
from .models import (
    CUSTOM_KINDS,
    STATUS_UNKNOWN,
    UNIT_COLORS,
    CustomInstance,
    Host,
    System,
)
from .roles import Role

UNIT_OPERATION = "oslo_unit"
# Roles a custom instance may have; diagnostics agents are instances only.
ROLES = (Role.DATABASE.value, Role.CENTRAL.value, Role.APPLICATION.value)
# Like the check in oslo_unit.sh.
_TARGET = re.compile(r"^[A-Za-z0-9@_.:-]{1,200}$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.:/-]{0,63}$")
_PRIORITY = re.compile(r"^\d{1,4}(\.\d{1,4})?$")
_ALLOWED = re.compile(r"oslo_unit allowed=(service|container) (\S+) status=(\S+)")


class CustomInstanceError(ValueError):
    """Invalid values for a custom instance."""


class UnitError(Exception):
    """oslo_unit failed on the host; the message is its last error line."""


@dataclass(frozen=True)
class UnitStatus:
    status: str  # running, stopped, starting, stopping, failed
    detail: str

    @property
    def color(self) -> str:
        return UNIT_COLORS.get(self.status, STATUS_UNKNOWN)


@dataclass(frozen=True)
class AllowedUnit:
    kind: str
    target: str
    status: str


def _error(fault: OperationFault) -> str:
    errors = [line.text for line in fault.result.log if line.severity.lower() == "error"]
    texts = [line.text for line in fault.result.log if line.text.startswith("[ERROR]")]
    found = texts or errors
    return found[-1] if found else fault.faultstring


async def run_unit(
    agent: HostAgentClient,
    action: str,
    kind: str = "",
    target: str = "",
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> list[str]:
    """Lines of oslo_unit <action> <kind> <target>. Raises UnitError if the script failed,
    SoapFaultError if the host agent refused it (bundle not installed or too old)."""
    arguments = {"PARAM-ACTION": action}
    if kind:
        arguments |= {"PARAM-KIND": kind, "PARAM-TARGET": target}
    try:
        started = await agent.execute_async(UNIT_OPERATION, arguments)
    except OperationFault as fault:
        raise UnitError(_error(fault)) from fault
    except SoapFaultError as exc:
        raise SoapFaultError(
            f"{UNIT_OPERATION} was rejected ({exc.faultstring}); "
            "are the OSLO operations of the host up to date?"
        ) from exc
    if not started.operation_id:
        raise SoapFaultError(f"{UNIT_OPERATION}: the host agent returned no operation ID")
    try:
        return await follow_operation(agent, UNIT_OPERATION, started.operation_id, sleep=sleep)
    except OperationFault as fault:
        raise UnitError(_error(fault)) from fault


async def unit_status(
    agent: HostAgentClient,
    action: str,
    custom: CustomInstance,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> UnitStatus:
    """Run status, start or stop for a custom instance; its status afterwards."""
    lines = await run_unit(agent, action, custom.kind, custom.target, sleep=sleep)
    values: dict[str, str] = {}
    for line in lines:
        for part in line.split():
            key, sep, value = part.partition("=")
            if sep and key in ("status", "detail"):
                values[key] = value
    if "status" not in values:
        raise UnitError(f"{UNIT_OPERATION} printed no status: {' | '.join(lines)[:300]}")
    return UnitStatus(values["status"], values.get("detail", ""))


async def allowed_units(
    agent: HostAgentClient, *, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
) -> list[AllowedUnit]:
    """The services and containers the host allows (oslo/allowed_units), with status."""
    lines = await run_unit(agent, "list", sleep=sleep)
    found = []
    for line in lines:
        match = _ALLOWED.search(line)
        if match:
            found.append(AllowedUnit(*match.groups()))
    return found


def apply_status(custom: CustomInstance, status: UnitStatus | None, now: datetime) -> None:
    """Store a status read from the host; None: not readable (UNKNOWN)."""
    custom.last_status = status.color if status else STATUS_UNKNOWN
    custom.unit_status = status.status if status else None
    custom.status_checked_at = now


# --- configuration -------------------------------------------------------------------------


@dataclass
class CustomInstanceValues:
    name: str
    host_id: int
    kind: str
    target: str
    role: str = Role.APPLICATION.value
    start_priority: str | None = None
    description: str | None = None
    system_id: int | None = None


async def check_values(
    session: AsyncSession, values: CustomInstanceValues, current: CustomInstance | None = None
) -> None:
    values.name = values.name.strip()
    values.target = values.target.strip()
    if not _NAME.match(values.name):
        raise CustomInstanceError(
            "Name: 1 to 64 characters, letters, digits, spaces and _ . : / - "
            "starting with a letter or digit"
        )
    if values.kind not in CUSTOM_KINDS:
        raise CustomInstanceError(f"Kind must be one of {', '.join(CUSTOM_KINDS)}")
    if not _TARGET.match(values.target):
        raise CustomInstanceError(
            "Service or container: 1 to 200 characters, letters, digits and @ _ . : -"
        )
    if values.role not in ROLES:
        raise CustomInstanceError(f"Role must be one of {', '.join(ROLES)}")
    priority = (values.start_priority or "").strip()
    if priority and not _PRIORITY.match(priority):
        raise CustomInstanceError("Start priority must be a number such as 3 or 0.5")
    values.start_priority = priority or None
    values.description = (values.description or "").strip() or None
    if await session.get(Host, values.host_id) is None:
        raise CustomInstanceError("Host not found")
    if values.system_id is not None and await session.get(System, values.system_id) is None:
        raise CustomInstanceError("System not found")
    same_name = await session.scalar(
        select(CustomInstance.id).where(
            func.lower(CustomInstance.name) == values.name.lower(),
            CustomInstance.id != (current.id if current else -1),
        )
    )
    if same_name is not None:
        raise CustomInstanceError(f"A custom instance named {values.name} exists already")
    same_unit = await session.scalar(
        select(CustomInstance.name).where(
            CustomInstance.host_id == values.host_id,
            CustomInstance.kind == values.kind,
            CustomInstance.target == values.target,
            CustomInstance.id != (current.id if current else -1),
        )
    )
    if same_unit is not None:
        raise CustomInstanceError(f"{values.kind} {values.target} is already {same_unit}")


def apply_values(custom: CustomInstance, values: CustomInstanceValues) -> None:
    changed_unit = (custom.host_id, custom.kind, custom.target) != (
        values.host_id,
        values.kind,
        values.target,
    )
    custom.name = values.name
    custom.host_id = values.host_id
    custom.kind = values.kind
    custom.target = values.target
    custom.role_name = values.role
    custom.start_priority = values.start_priority
    custom.description = values.description
    custom.system_id = values.system_id
    if changed_unit:
        custom.last_status = STATUS_UNKNOWN
        custom.unit_status = None
        custom.status_checked_at = None


async def _ensure_idle(session: AsyncSession, system_id: int | None) -> None:
    if system_id is not None:
        from .systems import SystemChangeError
        from .systems import _ensure_idle as ensure_system_idle

        try:
            await ensure_system_idle(session, system_id)
        except SystemChangeError as exc:
            raise CustomInstanceBusyError(str(exc)) from exc


class CustomInstanceBusyError(Exception):
    """An activity of the system runs; it cannot be changed now."""


async def save_custom_instance(
    session: AsyncSession, values: CustomInstanceValues, current: CustomInstance | None = None
) -> CustomInstance:
    """Create or change a custom instance; not while an activity runs for its system (old or
    new). The caller commits."""
    await check_values(session, values, current)
    if current is not None:
        await _ensure_idle(session, current.system_id)
    if values.system_id != (current.system_id if current else None):
        await _ensure_idle(session, values.system_id)
    custom = current or CustomInstance(last_status=STATUS_UNKNOWN)
    apply_values(custom, values)
    if current is None:
        session.add(custom)
    await session.flush()
    await session.refresh(custom, ["host", "system"])
    return custom


async def delete_custom_instance(session: AsyncSession, custom: CustomInstance) -> None:
    await _ensure_idle(session, custom.system_id)
    await session.delete(custom)
