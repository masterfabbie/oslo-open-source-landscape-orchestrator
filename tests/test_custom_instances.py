"""Custom instances: systemd services and Docker containers, started and stopped through the
OSLO operation oslo_unit, only if the host lists them in oslo/allowed_units."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

import test_mass
from conftest import hold_activities, make_user
from oslo.mock.landscape import MockUnit, Status
from test_mass import client, log

pytestmark = pytest.mark.anyio

# Systems A (DEV/01), B (DEV/00), C (HDV/02); A and B depend on C.
app, api, transport = test_mass.app, test_mass.api, test_mass.transport

SCRIPT = Path(__file__).parents[1] / "src/oslo/bundle_files/oslo/oslo_unit.sh"


# --- the script on the host ----------------------------------------------------------------


@pytest.fixture
def host_tools(tmp_path):
    """Stand-ins for systemctl and docker that log their calls; state in files."""
    tools = tmp_path / "bin"
    tools.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    (tools / "systemctl").write_text(
        f"""#!/bin/sh
echo "systemctl $*" >> {tmp_path}/calls
case "$1" in
  is-active)
    cat {state}/"$2" 2>/dev/null || echo inactive
    [ "$(cat {state}/"$2" 2>/dev/null)" = active ] ;;
  start) echo active > {state}/"$2" ;;
  stop) echo inactive > {state}/"$2" ;;
esac
"""
    )
    (tools / "docker").write_text(
        f"""#!/bin/sh
echo "docker $*" >> {tmp_path}/calls
case "$1" in
  inspect) [ -f {state}/"$4" ] || exit 1; cat {state}/"$4" ;;
  start) echo "running 0" > {state}/"$2" ;;
  stop) echo "exited 0" > {state}/"$2" ;;
esac
"""
    )
    for tool in tools.iterdir():
        tool.chmod(0o755)
    allowed = tmp_path / "allowed_units"
    allowed.write_text("# OSLO may manage these\nservice scc_daemon.service\ncontainer web\n")
    (state / "web").write_text("exited 137\n")

    def run(*arguments: str) -> subprocess.CompletedProcess:
        env = os.environ | {"OSLO_TEST_PATH": str(tools), "OSLO_ALLOWED_UNITS": str(allowed)}
        return subprocess.run(
            ["sh", str(SCRIPT), *arguments], capture_output=True, text=True, env=env
        )

    run.calls = tmp_path / "calls"  # type: ignore[attr-defined]
    return run


def test_script_status_start_stop(host_tools):
    result = host_tools("status", "service", "scc_daemon.service")
    assert result.returncode == 0
    assert result.stdout.strip() == "oslo_unit status=stopped detail=inactive"
    result = host_tools("start", "service", "scc_daemon.service")
    assert result.stdout.strip() == "oslo_unit status=running detail=active"
    # A container that ended with an error is "failed".
    assert "status=failed detail=exited(137)" in host_tools("status", "container", "web").stdout
    assert "status=running" in host_tools("start", "container", "web").stdout
    assert "status=stopped" in host_tools("stop", "container", "web").stdout
    listed = host_tools("list").stdout.splitlines()
    assert listed == [
        "oslo_unit allowed=service scc_daemon.service status=running",
        "oslo_unit allowed=container web status=stopped",
    ]


def test_script_refuses_what_the_host_does_not_allow(host_tools):
    result = host_tools("start", "service", "sshd.service")
    assert result.returncode == 1 and "is not listed in" in result.stdout
    for arguments in (
        ("start", "service", "a;reboot"),
        ("start", "timer", "scc_daemon.service"),
        ("restart", "service", "scc_daemon.service"),
        ("start", "service"),
    ):
        result = host_tools(*arguments)
        assert result.returncode == 1, arguments
        assert result.stdout.startswith("[ERROR]")
    # Nothing was started or stopped.
    assert not host_tools.calls.exists()


# --- configuration ------------------------------------------------------------------------


async def host_ids(api) -> dict[str, int]:
    return {h["name"]: h["id"] for h in (await api.get("/api/hosts")).json()}


async def system_ids(api) -> dict[str, int]:
    return {s["name"]: s["id"] for s in (await api.get("/api/systems")).json()}


@pytest.fixture
def units(landscape):
    """sapapp1 has the OSLO operations and three units, two of them allowed."""
    host = landscape.host("sapapp1")
    host.bundle_version = "1.2.0"
    host.units += [
        MockUnit("service", "scc_daemon.service"),
        MockUnit("container", "web"),
        MockUnit("service", "sshd.service", running=True, allowed=False),
    ]
    return host.units


async def add(api, **values) -> dict:
    hosts = await host_ids(api)
    body = {
        "name": "SCC",
        "host_id": hosts["sapapp1"],
        "kind": "service",
        "target": "scc_daemon.service",
    } | values
    response = await api.post("/api/custom-instances", json=body)
    assert response.status_code == 201, response.text
    return response.json()


async def test_define_custom_instances(app, api, units):
    hosts = await host_ids(api)
    allowed = (await api.get(f"/api/hosts/{hosts['sapapp1']}/allowed-units")).json()
    assert [(u["kind"], u["target"], u["status"]) for u in allowed] == [
        ("service", "scc_daemon.service", "stopped"),
        ("container", "web", "stopped"),
    ]
    # Without the OSLO operations the host cannot tell.
    missing = await api.get(f"/api/hosts/{hosts['sapdb1']}/allowed-units")
    assert missing.status_code == 502 and "OSLO operations" in missing.text

    systems = await system_ids(api)
    scc = await add(api, system_id=systems["A"], start_priority="2")
    assert scc["label"] == "SCC" and scc["role"] == "application"
    assert scc["host_name"] == "sapapp1" and scc["system_name"] == "A"
    # Read once when defined.
    assert scc["last_status"] == "GRAY" and scc["unit_status"] == "stopped"
    allowed = (await api.get(f"/api/hosts/{hosts['sapapp1']}/allowed-units")).json()
    assert allowed[0]["custom_instance_id"] == scc["id"]

    base = {"name": "X", "host_id": hosts["sapapp1"], "kind": "service", "target": "x.service"}
    for wrong, message in (
        ({"name": "scc"}, "exists already"),
        ({"target": "scc_daemon.service"}, "is already SCC"),
        ({"target": "a b"}, "Service or container"),
        ({"start_priority": "first"}, "Start priority"),
        ({"host_id": 999}, "Host not found"),
        ({"system_id": 999}, "System not found"),
    ):
        response = await api.post("/api/custom-instances", json=base | wrong)
        assert response.status_code == 422 and message in response.text, (wrong, response.text)
    assert (await api.post("/api/custom-instances", json=base | {"kind": "pod"})).status_code == 422

    changed = await api.put(
        f"/api/custom-instances/{scc['id']}",
        json=base | {"name": "SCC", "target": "scc_daemon.service", "role": "central"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["role"] == "central" and changed.json()["system_id"] is None

    changes = (
        await api.get("/api/config-changes", params={"object_type": "custom_instance"})
    ).json()
    assert {c["action"] for c in changes} >= {"created", "updated"}

    async with client(app, await make_user(app, "op", "operator")) as operator:
        assert (await operator.get("/api/custom-instances")).status_code == 200
        assert (await operator.post("/api/custom-instances", json=base)).status_code == 403
        assert (await operator.delete(f"/api/custom-instances/{scc['id']}")).status_code == 403

    assert (await api.delete(f"/api/custom-instances/{scc['id']}")).status_code == 204
    assert (await api.get("/api/custom-instances")).json() == []


# --- operations ---------------------------------------------------------------------------


async def run(app, api, path: str) -> dict:
    response = await api.post(path)
    assert response.status_code == 202, response.text
    await app.state.runner.wait(response.json()["id"])
    return (await api.get(f"/api/activities/{response.json()['id']}")).json()


async def test_start_and_stop_on_their_own(app, api, units):
    systems = await system_ids(api)
    unassigned = await add(api, name="Web", kind="container", target="web")
    refused = await api.post(f"/api/custom-instances/{unassigned['id']}/start")
    assert refused.status_code == 409 and "not assigned" in refused.text

    await api.delete(f"/api/custom-instances/{unassigned['id']}")
    web = await add(api, name="Web2", kind="container", target="web", system_id=systems["A"])
    activity = await run(app, api, f"/api/custom-instances/{web['id']}/start")
    assert activity["status"] == "SUCCEEDED", log(activity)
    assert activity["target_type"] == "CUSTOM_INSTANCE" and activity["target_label"] == "Web2"
    assert any("requested via host agent of sapapp1: starting" in m for m in log(activity))
    assert units[1].status(0) == "running" or units[1].running

    system = next(
        s for s in (await api.get("/api/landscape")).json()["systems"] if s["name"] == "A"
    )
    (row,) = system["custom_instances"]
    assert row["status"] == "GREEN" and row["unit_status"] == "running"
    assert row["kind"] == "container" and row["host"]["name"] == "sapapp1"
    # The instance of A is stopped: the system is mixed.
    assert system["status"] == "YELLOW"

    activity = await run(app, api, f"/api/custom-instances/{web['id']}/restart")
    assert activity["status"] == "SUCCEEDED", log(activity)
    messages = log(activity)
    assert any("Stop of Web2" in m for m in messages)
    assert any("Start of Web2" in m for m in messages)

    async with client(app, await make_user(app, "view", "viewer")) as viewer:
        assert (await viewer.post(f"/api/custom-instances/{web['id']}/stop")).status_code == 403


async def test_not_allowed_or_broken(app, api, units):
    systems = await system_ids(api)
    sshd = await add(api, name="SSH", target="sshd.service", system_id=systems["A"])
    activity = await run(app, api, f"/api/custom-instances/{sshd['id']}/stop")
    assert activity["status"] == "FAILED"
    assert "is not listed in oslo/allowed_units" in activity["error"]
    assert units[2].running  # untouched

    units[0].broken = True
    scc = await add(api, system_id=systems["B"])
    activity = await run(app, api, f"/api/custom-instances/{scc['id']}/start")
    assert (
        activity["status"] == "FAILED"
        and "systemctl start scc_daemon.service failed" in (activity["error"])
    )


async def test_part_of_system_operations(app, api, landscape, units):
    """A service with role "database" starts with the database, before the application
    server, and stops after it."""
    systems = await system_ids(api)
    await add(api, role="database", system_id=systems["A"])
    activity = await run(app, api, f"/api/systems/{systems['A']}/start")
    assert activity["status"] == "SUCCEEDED", log(activity)
    messages = log(activity)
    scc = next(i for i, m in enumerate(messages) if m.startswith("Start of SCC"))
    dev = next(i for i, m in enumerate(messages) if m.startswith("Start of DEV/01"))
    assert scc < dev
    assert units[0].running
    assert landscape.host("sapapp1").instance(1).status(landscape.clock()) is Status.RUNNING

    activity = await run(app, api, f"/api/systems/{systems['A']}/stop")
    assert activity["status"] == "SUCCEEDED", log(activity)
    messages = log(activity)
    scc = next(i for i, m in enumerate(messages) if m.startswith("Stop of SCC"))
    dev = next(i for i, m in enumerate(messages) if m.startswith("Stop of DEV/01"))
    assert dev < scc
    assert units[0].status(landscape.clock()) == "stopped"

    # "Refresh status" and the discovery read it too.
    units[0].running = True
    refreshed = await api.post(f"/api/systems/{systems['A']}/refresh")
    assert refreshed.status_code == 200, refreshed.text
    (custom,) = (await api.get("/api/custom-instances")).json()
    assert custom["last_status"] == "GREEN" and custom["unit_status"] == "running"
    units[0].running = False
    hosts = await host_ids(api)
    assert (await api.post(f"/api/hosts/{hosts['sapapp1']}/discover")).status_code == 200
    (custom,) = (await api.get("/api/custom-instances")).json()
    assert custom["last_status"] == "GRAY" and custom["unit_status"] == "stopped"
    # The discovery as an activity logs them.
    discovery = await test_mass.run_mass(
        app, api, operation="discover", target_type="HOST", target_ids=[hosts["sapapp1"]]
    )
    child = (await api.get(f"/api/activities/{discovery['id'] + 1}")).json()
    assert "Custom instances: SCC:stopped" in log(child)

    overview = (await api.get("/api/overview")).json()
    in_overview = next(s for s in overview["systems"] if s["name"] == "A")
    assert in_overview["custom_instances"] == [
        {"id": custom["id"], "label": "SCC", "status": "GRAY"}
    ]


async def test_export_and_import(app, api, units):
    systems = await system_ids(api)
    await add(
        api,
        role="central",
        start_priority="1",
        description="Cloud Connector",
        system_id=systems["C"],
    )
    data = (await api.post("/api/export", json={"parts": ["systems"]})).json()
    exported = next(s for s in data["systems"] if s["name"] == "C")
    assert exported["custom_instances"] == [
        {
            "name": "SCC",
            "host": "sapapp1",
            "kind": "service",
            "target": "scc_daemon.service",
            "role": "central",
            "start_priority": "1",
            "description": "Cloud Connector",
        }
    ]
    custom = (await api.get("/api/custom-instances")).json()[0]
    assert (await api.delete(f"/api/custom-instances/{custom['id']}")).status_code == 204
    exported["custom_instances"].append(
        {"name": "Lost", "host": "nohost", "kind": "service", "target": "x.service"}
    )
    data["systems"] = [exported]
    body = {"data": data, "mode": "update", "apply": True}
    report = await api.post("/api/import", json=body)
    assert report.status_code == 200, report.text
    (entry,) = [e for e in report.json()["items"] if e["name"] == "C"]
    assert entry["action"] == "updated" and "custom instance Lost (nohost)" in entry["message"]
    (custom,) = (await api.get("/api/custom-instances")).json()
    assert custom["system_name"] == "C" and custom["role"] == "central"


async def test_not_changed_while_its_system_is_busy(app, api, units):
    systems = await system_ids(api)
    scc = await add(api, system_id=systems["A"])
    gate = hold_activities(app)
    started = await api.post(f"/api/systems/{systems['A']}/start")
    assert started.status_code == 202
    body = {k: scc[k] for k in ("name", "host_id", "kind", "target", "role")}
    changed = await api.put(f"/api/custom-instances/{scc['id']}", json=body)
    assert changed.status_code == 409 and "still running" in changed.text
    assert (await api.delete(f"/api/custom-instances/{scc['id']}")).status_code == 409
    # Also not into a busy system.
    other = await add(api, name="Web", kind="container", target="web")
    moved = await api.put(
        f"/api/custom-instances/{other['id']}",
        json={
            **body,
            "name": "Web",
            "kind": "container",
            "target": "web",
            "system_id": systems["A"],
        },
    )
    assert moved.status_code == 409
    gate.set()
    await app.state.runner.wait(started.json()["id"])
    assert (await api.delete(f"/api/custom-instances/{scc['id']}")).status_code == 204


async def test_system_of_services_only(app, api, units):
    """A host with nothing OSLO knows as an instance: the system is created empty or with
    its services right away, and starts and stops them."""
    empty = await api.post("/api/systems", json={"name": "Empty"})
    assert empty.status_code == 201, empty.text
    assert empty.json()["instances"] == [] and empty.json()["custom_instances"] == []
    landscape_rows = (await api.get("/api/landscape")).json()["systems"]
    assert next(s for s in landscape_rows if s["name"] == "Empty")["status"] == "UNKNOWN"
    activity = await run(app, api, f"/api/systems/{empty.json()['id']}/start")
    assert (
        activity["status"] == "FAILED"
        and "no instances, services or containers" in (activity["error"])
    )

    hosts = await host_ids(api)
    unit = {"host_id": hosts["sapapp1"], "kind": "service", "target": "scc_daemon.service"}
    wrong = await api.post(
        "/api/systems",
        json={"name": "SCC", "custom_instances": [unit | {"name": "SCC", "target": "a b"}]},
    )
    assert wrong.status_code == 422 and "SCC: Service or container" in wrong.text
    # Nothing of it was kept.
    assert "SCC" not in {s["name"] for s in (await api.get("/api/systems")).json()}

    body = {
        "name": "SCC",
        "custom_instances": [
            unit | {"name": "Connector", "role": "central"},
            {"host_id": hosts["sapapp1"], "kind": "container", "target": "web", "name": "Web"},
        ],
    }
    created = await api.post("/api/systems", json=body)
    assert created.status_code == 201, created.text
    system = created.json()
    customs = {c["name"]: c for c in system["custom_instances"]}
    assert set(customs) == {"Connector", "Web"}
    assert customs["Connector"]["role"] == "central"
    # Read once when created.
    assert customs["Web"]["unit_status"] == "stopped"

    activity = await run(app, api, f"/api/systems/{system['id']}/start")
    assert activity["status"] == "SUCCEEDED", log(activity)
    messages = log(activity)
    connector = next(i for i, m in enumerate(messages) if m.startswith("Start of Connector"))
    web = next(i for i, m in enumerate(messages) if m.startswith("Start of Web"))
    assert connector < web  # central services before application servers
    row = next(
        s for s in (await api.get("/api/landscape")).json()["systems"] if s["id"] == system["id"]
    )
    assert row["status"] == "GREEN"
    activity = await run(app, api, f"/api/systems/{system['id']}/stop")
    assert activity["status"] == "SUCCEEDED", log(activity)
    assert not units[0].running and not units[1].running
