"""Reports of versions (Berichte): parsing of the kernel version and /api/reports."""

from __future__ import annotations

import pytest

import test_mass
from conftest import make_user
from oslo.reports import KernelVersion, kernel_version
from test_mass import client

pytestmark = pytest.mark.anyio

app, api, transport = test_mass.app, test_mass.api, test_mass.transport


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("753, patch 1100, changelist 2200000", KernelVersion("7.53", "1100", "2200000")),
        ("793, patch 200", KernelVersion("7.93", "200", None)),
        ("789", KernelVersion("7.89", None, None)),
        ("9000, patch 12", KernelVersion("9000", "12", None)),
        ("", None),
        (None, None),
        ("unknown", None),
    ],
)
def test_kernel_version(text, expected):
    assert kernel_version(text) == expected


def test_kernel_version_display():
    assert KernelVersion("7.53", "1100", None).display == "7.53 PL1100"
    assert KernelVersion("7.89", None, None).display == "7.89"


async def test_report(app, api):
    data = (await api.get("/api/reports")).json()
    hosts = {h["name"]: h for h in data["hosts"]}
    assert set(hosts) == {"sapapp1", "sapdb1"}
    assert hosts["sapapp1"]["hostagent"] and hosts["sapapp1"]["instance_count"] == 2
    assert hosts["sapapp1"]["bundle_state"] == "missing"
    assert hosts["sapapp1"]["checked_at"]

    instances = {i["label"]: i for i in data["instances"]}
    assert set(instances) == {"DEV/00", "DEV/01", "HDV/02"}
    dev = instances["DEV/00"]
    assert dev["kernel"] == "7.53 PL1100" and dev["kernel_patch"] == "1100"
    assert dev["version_info"] == "753, patch 1100, changelist 2200000"
    assert dev["system"]["name"] == "B" and dev["host"]["name"] == "sapapp1"
    assert instances["HDV/02"]["type"] == "hana"

    databases = data["databases"]
    assert databases and all(d["host"]["name"] for d in databases)
    # Databases of the HANA instance belong to its system.
    hana = [d for d in databases if d["instance"] == "HDV/02"]
    assert hana and all(d["system"]["name"] == "C" for d in hana)

    systems = {s["name"]: s for s in data["systems"]}
    assert systems["A"]["kernels"] == [{"version": "7.53 PL1100", "count": 1}]
    assert not systems["A"]["mixed"]
    assert systems["C"]["database_releases"]


async def test_report_mixed_kernels_and_unassigned(app, api, transport):
    instances = {i["label"]: i["id"] for i in (await api.get("/api/instances")).json()}
    # Put both DEV instances into one system; then give one of them another patch level.
    await api.delete(f"/api/systems/2/instances/{instances['DEV/00']}")
    body = {"instance_ids": [instances["DEV/00"]]}
    assert (await api.post("/api/systems/1/instances", json=body)).status_code == 200
    host = next(h for h in transport.landscape.hosts if h.name == "sapapp1")
    instance = next(i for i in host.instances if i.nr == 0)
    instance.version_info = "753, patch 1200, changelist 2300000"
    assert (await api.post("/api/hosts/1/discover")).status_code == 200

    data = (await api.get("/api/reports")).json()
    system = next(s for s in data["systems"] if s["name"] == "A")
    assert system["mixed"] and len(system["kernels"]) == 2

    # An instance without a system is listed as well.
    await api.delete(f"/api/systems/3/instances/{instances['HDV/02']}")
    data = (await api.get("/api/reports")).json()
    hana = next(i for i in data["instances"] if i["label"] == "HDV/02")
    assert hana["system"] is None and hana["pool"] is None


async def test_report_for_viewers(app, api):
    async with client(app, await make_user(app, "view", "viewer")) as viewer:
        assert (await viewer.get("/api/reports")).status_code == 200
    async with client(app) as anonymous:
        assert (await anonymous.get("/api/reports")).status_code == 401
