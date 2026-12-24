"""Register, unregister and re-register the instance agent (sapstartsrv) of an instance."""

from __future__ import annotations

import socket

import pytest

import test_mass
from oslo.clients import (
    HostAgentClient,
    InvalidCredentialsError,
    SapControlClient,
    SoapConnectionError,
)

pytestmark = pytest.mark.anyio

# Systems A (DEV/01, instance 1), B (DEV/00, instance 2), C (HDV/02, instance 3); stopped.
app, api, transport = test_mass.app, test_mass.api, test_mass.transport


async def run(app, api, path: str, body: dict | None = None) -> dict:
    response = await api.post(path, json=body) if body else await api.post(path)
    assert response.status_code == 202, response.text
    activity_id = response.json()["id"]
    await app.state.runner.wait(activity_id)
    return (await api.get(f"/api/activities/{activity_id}")).json()


def messages(activity: dict) -> list[str]:
    return [e["message"] for e in activity["entries"]]


async def test_unregister_and_register(app, api, landscape):
    agent = landscape.host("sapapp1").instance(1)
    unregistered = await run(app, api, "/api/instances/1/unregister")
    assert unregistered["status"] == "SUCCEEDED", messages(unregistered)
    assert not agent.service_running
    lines = messages(unregistered)
    # The host agent's lines come into the log.
    assert "saphostcontrol: 'sapstartsrv -unreg' successfully executed" in lines
    assert "UnregisterInstanceService succeeded" in lines
    instance = next(i for i in (await api.get("/api/instances")).json() if i["id"] == 1)
    assert instance["last_status"] == "UNKNOWN"
    assert (await api.get("/api/instances/1/processes")).json()["error"]

    registered = await run(app, api, "/api/instances/1/register")
    assert registered["status"] == "SUCCEEDED", messages(registered)
    assert agent.service_running
    assert "saphostcontrol: Executing 'sapstartsrv -reg'" in messages(registered)
    assert "sapstartsrv answers; instance status: GRAY" in messages(registered)
    done = [e for e in registered["entries"] if e["event"] in ("op_started", "op_done")]
    assert [e["event"] for e in done] == ["op_started", "op_done"]
    assert {e["subject"] for e in done} == {"DEV/01"}


async def test_reregister_is_refused_while_processes_run(app, api):
    started = await run(app, api, "/api/instances/2/start")
    assert started["status"] == "SUCCEEDED"
    refused = await run(app, api, "/api/instances/2/reregister")
    assert refused["status"] == "FAILED"
    assert "Processes of the instance are still running" in refused["error"]
    assert not any("RegisterInstanceService" in m for m in messages(refused))

    await run(app, api, "/api/instances/2/stop")
    again = await run(app, api, "/api/instances/2/reregister")
    assert again["status"] == "SUCCEEDED", messages(again)
    calls = [m for m in messages(again) if m.endswith("InstanceService succeeded")]
    assert calls == ["UnregisterInstanceService succeeded", "RegisterInstanceService succeeded"]


async def test_stopped_instance_without_sapstartsrv_goes_ahead(app, api, landscape):
    landscape.host("sapapp1").instance(1).service_running = False
    result = await run(app, api, "/api/instances/1/unregister")
    assert result["status"] == "SUCCEEDED", messages(result)
    assert "The host agent does not report the instance as running; going ahead" in messages(result)


async def refused(app, api, instance: int, operation: str = "reregister") -> str:
    result = await run(app, api, f"/api/instances/{instance}/{operation}")
    assert result["status"] == "FAILED", messages(result)
    # Nothing was unregistered.
    assert not any("RegisterInstanceService" in m for m in messages(result))
    assert not any("sapstartsrv -unreg" in m for m in messages(result))
    return result["error"]


@pytest.mark.parametrize("operation", ["unregister", "reregister"])
async def test_running_instance_without_sapstartsrv_is_refused(app, api, landscape, operation):
    await run(app, api, "/api/instances/2/start")
    landscape.host("sapapp1").instance(0).service_running = False
    error = await refused(app, api, 2, operation)
    assert "The host agent reports the instance as running" in error


async def test_hanging_sapstartsrv_is_refused(app, api, landscape):
    agent = landscape.host("sapapp1").instance(1)
    agent.service_hangs = True
    error = await refused(app, api, 1)
    assert "Cannot tell whether the instance is stopped" in error and "timeout" in error
    assert "Restart instance agent (forced)" in error
    assert agent.service_running
    # Registering unregisters nothing and has no check (it waits for the sapstartsrv).
    agent.service_hangs = False
    registered = await run(app, api, "/api/instances/1/register")
    assert registered["status"] == "SUCCEEDED"


async def test_error_of_sapstartsrv_is_refused(app, api, monkeypatch):
    async def denied(self):
        raise InvalidCredentialsError("Invalid Credentials")

    monkeypatch.setattr(SapControlClient, "get_process_list", denied)
    error = await refused(app, api, 1)
    assert "Invalid Credentials" in error and "forced" not in error


async def test_failing_host_agent_is_refused(app, api, landscape, monkeypatch):
    landscape.host("sapapp1").instance(1).service_running = False

    async def broken(self, *args, **kwargs):
        raise SoapConnectionError("timeout calling ListInstances")

    monkeypatch.setattr(HostAgentClient, "list_instances", broken)
    assert "ListInstances failed" in await refused(app, api, 1)


async def test_only_a_closed_port_counts_as_refused():
    """With real sockets: the errors of httpx differ from those of the mock."""
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        port = server.getsockname()[1]
        for host in ("127.0.0.1", "localhost"):  # nobody listens yet
            async with SapControlClient(host, 0, port=port) as client:
                with pytest.raises(SoapConnectionError) as closed:
                    await client.get_process_list()
            assert closed.value.refused and not closed.value.timed_out
        server.listen()
        async with SapControlClient("127.0.0.1", 0, port=port, timeout=0.2) as client:
            with pytest.raises(SoapConnectionError) as silent:
                await client.get_process_list()
        assert silent.value.timed_out and not silent.value.refused
    async with SapControlClient("no-such-host.invalid", 0) as client:
        with pytest.raises(SoapConnectionError) as unknown:
            await client.get_process_list()
    assert not unknown.value.refused and not unknown.value.timed_out


async def test_only_for_instances_and_in_the_catalog(app, api):
    assert (await api.post("/api/systems/1/register")).status_code == 422
    operations = {o["key"]: o for o in (await api.get("/api/landscape")).json()["operations"]}
    assert operations["register"]["targets"] == ["INSTANCE"]
    assert operations["unregister"]["danger"] and operations["reregister"]["danger"]
    assert operations["reregister"]["labels"] == {"INSTANCE": "op.reregister"}
    # As a mass operation on two instances.
    body = {"operation": "reregister", "target_type": "INSTANCE", "target_ids": [1, 3]}
    mass = await run(app, api, "/api/mass-operations", body)
    assert mass["status"] == "SUCCEEDED" and len(mass["children"]) == 2
