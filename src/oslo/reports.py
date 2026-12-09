"""Reports: versions of hosts, instances, databases and systems for patch planning.

Only what the discovery already stored; nothing is read from the hosts here. The browser
filters, sorts, groups and exports the lists (frontend/src/reports).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .bundles import host_state
from .landscape import instance_type
from .models import Database, Host, Instance, Pool, System


@dataclass(frozen=True)
class KernelVersion:
    release: str  # e.g. "7.53"
    patch: str | None  # e.g. "1100"
    changelist: str | None

    @property
    def display(self) -> str:
        """E.g. "7.53 PL1100"; the patch level is what security notes refer to."""
        return f"{self.release} PL{self.patch}" if self.patch else self.release


# Assumption: mSapVersionInfo of ListInstances reads "753, patch 1100, changelist 2200000"
# (as in the simulated host agent); a text in another form is shown as it is.
_VERSION_INFO = re.compile(
    r"^\s*(?P<release>\d{3,})\s*(?:\([^)]*\))?\s*"
    r"(?:,\s*patch\s+(?P<patch>\d+))?\s*(?:,\s*changelist\s+(?P<changelist>\d+))?",
    re.IGNORECASE,
)


def kernel_version(info: str | None) -> KernelVersion | None:
    """Kernel release, patch and changelist from the version text of an instance."""
    match = _VERSION_INFO.match(info or "")
    if not match:
        return None
    release = match["release"]
    # "753" → "7.53", "793" → "7.93"; four digits (e.g. "9000") stay as they are.
    if len(release) == 3:
        release = f"{release[0]}.{release[1:]}"
    return KernelVersion(release, match["patch"], match["changelist"])


def _ref(item: System | Pool | None) -> dict[str, Any] | None:
    return {"id": item.id, "name": item.name} if item is not None else None


def _instance_version(instance: Instance) -> str | None:
    version = kernel_version(instance.sap_version_info)
    return version.display if version else instance.sap_version_info


async def version_report(session: AsyncSession, active_bundle: str | None) -> dict[str, Any]:
    """Hosts, instances, databases and systems with their versions."""
    hosts = list(
        await session.scalars(
            select(Host).order_by(func.lower(Host.name)).options(selectinload(Host.instances))
        )
    )
    instances = list(
        await session.scalars(
            select(Instance).options(
                selectinload(Instance.host),
                selectinload(Instance.sid),
                selectinload(Instance.system).selectinload(System.pool),
            )
        )
    )
    databases = list(
        await session.scalars(
            select(Database).options(
                selectinload(Database.host),
                selectinload(Database.system).selectinload(System.pool),
                selectinload(Database.instance)
                .selectinload(Instance.system)
                .selectinload(System.pool),
                selectinload(Database.instance).selectinload(Instance.sid),
            )
        )
    )
    systems = list(
        await session.scalars(
            select(System)
            .order_by(func.lower(System.name), System.name)
            .options(selectinload(System.pool))
        )
    )

    host_rows = [
        {
            "id": h.id,
            "name": h.name,
            "pool": _ref(h.pool),
            "stage": h.stage,
            "os": h.os_pretty_name,
            "kernel": " ".join(p for p in (h.os_name, h.os_version) if p) or None,
            "cpu_count": h.cpu_count,
            "memory_kb": h.memory_kb,
            "hostagent": h.hostagent_version,
            "bundle_version": h.bundle_version if h.bundle_version != "none" else None,
            "bundle_state": host_state(h, active_bundle),
            "reachable": h.reachable,
            "instance_count": len(h.instances),
            "checked_at": h.last_discovery_at,
        }
        for h in hosts
    ]

    instance_rows = []
    for i in sorted(instances, key=lambda i: (i.sid.name, i.number, i.host.name)):
        version = kernel_version(i.sap_version_info)
        system = i.system
        instance_rows.append(
            {
                "id": i.id,
                "label": i.label,
                "sid": i.sid.name,
                "number": i.number,
                "type": instance_type(i),
                "host": {"id": i.host.id, "name": i.host.name},
                "system": _ref(system),
                "pool": _ref(system.pool) if system else None,
                "stage": system.stage if system else None,
                "kernel": version.display if version else None,
                "kernel_release": version.release if version else None,
                "kernel_patch": version.patch if version else None,
                "changelist": version.changelist if version else None,
                # As the host agent reported it, also when it could not be split up.
                "version_info": i.sap_version_info,
                "status": i.last_status,
                "checked_at": i.host.last_discovery_at,
            }
        )

    database_rows = []
    for d in sorted(databases, key=lambda d: (d.host.name, d.label)):
        # A database of an instance (HANA tenant) belongs to the system of the instance.
        system = d.system or (d.instance.system if d.instance else None)
        database_rows.append(
            {
                "id": d.id,
                "label": d.label,
                "name": d.name,
                "type": d.type,
                "vendor": d.vendor,
                "release": d.release,
                "host": {"id": d.host.id, "name": d.host.name},
                "instance": d.instance.label if d.instance else None,
                "system": _ref(system),
                "pool": _ref(system.pool) if system else None,
                "stage": system.stage if system else None,
                "status": d.last_status,
                "checked_at": d.host.last_discovery_at,
            }
        )

    system_rows = []
    for system in systems:
        own = [i for i in instances if i.system_id == system.id]
        # Diagnostics agents have their own kernel and do not make a system "mixed".
        kernels = Counter(
            _instance_version(i) or "" for i in own if not i.is_agent and i.sap_version_info
        )
        releases = Counter(
            d["release"] or ""
            for d in database_rows
            if d["system"] and d["system"]["id"] == system.id and d["release"]
        )
        system_rows.append(
            {
                "id": system.id,
                "name": system.name,
                "pool": _ref(system.pool),
                "stage": system.stage,
                "instance_count": len(own),
                # Hosts of the instances and databases; "read versions again" discovers them.
                "host_ids": sorted(
                    {i.host_id for i in own}
                    | {
                        d["host"]["id"]
                        for d in database_rows
                        if d["system"] and d["system"]["id"] == system.id
                    }
                ),
                "kernels": [{"version": v, "count": n} for v, n in sorted(kernels.items())],
                # More than one kernel version among the instances of the system.
                "mixed": len(kernels) > 1,
                "database_releases": [
                    {"version": v, "count": n} for v, n in sorted(releases.items())
                ],
            }
        )

    return {
        "hosts": host_rows,
        "instances": instance_rows,
        "databases": database_rows,
        "systems": system_rows,
    }
