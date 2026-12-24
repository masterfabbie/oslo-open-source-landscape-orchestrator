"""Hosts in pools, the stage of a host and the context parameters OSLO_STAGE and OSLO_POOL."""

from __future__ import annotations

import pytest

import test_mass
from conftest import make_user
from oslo.customspec import instance_arguments
from oslo.models import Host, Instance, Pool, Sid, System
from test_custom import OSLO_TEST, finished
from test_mass import client

pytestmark = pytest.mark.anyio

app, api, transport = test_mass.app, test_mass.api, test_mass.transport


async def pool(api, name: str) -> int:
    response = await api.post("/api/pools", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def test_hosts_in_pools_and_stages(app, api):
    erp = await pool(api, "ERP")
    response = await api.put("/api/hosts/1/pool", json={"pool_id": erp})
    assert response.status_code == 200 and response.json()["pool_id"] == erp
    assert (await api.put("/api/hosts/1/pool", json={"pool_id": 99})).status_code == 422
    assert (await api.put("/api/hosts/99/pool", json={"pool_id": erp})).status_code == 404
    listed = (await api.get(f"/api/pools/{erp}")).json()
    assert listed["host_ids"] == [1] and listed["system_ids"] == []

    response = await api.put("/api/hosts/1/stage", json={"stage": "quality"})
    assert response.status_code == 200 and response.json()["stage"] == "quality"
    assert (await api.put("/api/hosts/1/stage", json={"stage": "qas"})).status_code == 422
    host = (await api.get("/api/hosts/1")).json()
    assert host["stage"] == "quality" and host["pool_id"] == erp
    row = next(h for h in (await api.get("/api/landscape")).json()["hosts"] if h["id"] == 1)
    assert row["stage"] == "quality" and row["pool"] == {"id": erp, "name": "ERP"}

    # Another pool, then none; deleting a pool takes its hosts out.
    other = await pool(api, "CRM")
    await api.put("/api/hosts/1/pool", json={"pool_id": other})
    assert (await api.get(f"/api/pools/{erp}")).json()["host_ids"] == []
    assert (await api.delete(f"/api/pools/{other}")).status_code == 204
    assert (await api.get("/api/hosts/1")).json()["pool_id"] is None

    changes = (await api.get("/api/config-changes", params={"object_type": "host"})).json()
    fields = {f for c in changes for f in c["changes"]}
    assert {"pool", "stage"} <= fields
    async with client(app, await make_user(app, "op", "operator")) as operator:
        assert (await operator.put("/api/hosts/1/stage", json={"stage": None})).status_code == 403


def test_context_parameters():
    host = Host(name="sapapp1", stage="quality")
    host.pool = Pool(name="Hosts")
    instance = Instance(number="00", hostname="sapapp1", features="ABAP")
    instance.host, instance.sid = host, Sid(name="DEV")
    system = System(name="DEV", instances=[instance])
    system.pool = None
    arguments = instance_arguments(instance, system)
    assert arguments["OSLO_STAGE"] == "qas" and arguments["OSLO_POOL"] == "Hosts"
    system.stage, system.pool = "preprod", Pool(name="ERP")
    arguments = instance_arguments(instance, system)
    assert arguments["OSLO_STAGE"] == "pre" and arguments["OSLO_POOL"] == "ERP"
    host.stage, host.pool, system.stage, system.pool = None, None, None, None
    assert "OSLO_STAGE" not in instance_arguments(instance, system)
    assert "OSLO_POOL" not in instance_arguments(instance, system)


async def test_scripts_get_stage_and_pool(app, api, landscape):
    assert (await api.post("/api/custom-operations", json=OSLO_TEST)).status_code == 201
    host_operation = OSLO_TEST | {"key": "oslo_host", "target": "HOST"}
    assert (await api.post("/api/custom-operations", json=host_operation)).status_code == 201
    erp = await pool(api, "ERP")
    await api.put("/api/hosts/1/stage", json={"stage": "development"})
    await api.put("/api/hosts/1/pool", json={"pool_id": erp})

    async def arguments(path: str) -> list[str]:
        landscape.operation_runs.clear()
        response = await api.post(path, json={"parameters": {"RC": 0}})
        assert response.status_code == 202, response.text
        activity = await finished(app, api, response.json()["id"])
        assert activity["status"] == "SUCCEEDED"
        logged.extend(e["message"] for e in activity["entries"])
        return next(iter(landscape.operation_runs.values())).arguments

    logged: list[str] = []

    # The system has neither stage nor pool: those of the host.
    assert (await arguments("/api/instances/2/operations/oslo_test"))[-2:] == ["dev", "ERP"]
    systems = (await api.get("/api/landscape")).json()["systems"]
    system_id = next(s["id"] for s in systems if any(i["id"] == 2 for i in s["instances"]))
    crm = await pool(api, "CRM")
    name = next(s["name"] for s in systems if s["id"] == system_id)
    await api.patch(f"/api/systems/{system_id}", json={"name": name, "stage": "production"})
    await api.put(f"/api/systems/{system_id}/pool", json={"pool_id": crm})
    assert (await arguments("/api/instances/2/operations/oslo_test"))[-2:] == ["prd", "CRM"]
    assert (await arguments("/api/hosts/1/operations/oslo_host"))[-2:] == ["dev", "ERP"]
    # The context parameters are in the log of the activity, the parameters are not repeated.
    context = [m for m in logged if m.startswith("Context parameters: ")]
    assert "OSLO_POOL=ERP" in context[-1] and "OSLO_STAGE=dev" in context[-1]
    assert "PHYSICAL_HOSTNAME=sapapp1" in context[-1] and "PARAM-" not in context[-1]


async def test_unreachable_hosts_by_stage(app, api):
    host = (await api.post("/api/hosts", json={"name": "offline", "hostagent_port": 4711})).json()
    await api.put(f"/api/hosts/{host['id']}/stage", json={"stage": "development"})
    await api.post(f"/api/hosts/{host['id']}/discover")

    async def unreachable() -> list[str]:
        items = (await api.get("/api/overview")).json()["attention"]
        return [i["values"]["host"] for i in items if i["rule"] == "host_unreachable"]

    assert await unreachable() == ["offline"]
    only = {"host_unreachable": {"enabled": True, "stages": ["production"]}}
    assert (await api.put("/api/attention-rules", json={"rules": only})).status_code == 200
    assert await unreachable() == []
    bad = {"host_unreachable": {"enabled": True, "stages": ["bad"]}}
    assert (await api.put("/api/attention-rules", json={"rules": bad})).status_code == 422


async def test_stage_and_pool_when_creating_hosts(app, api):
    qas = await pool(api, "QAS")
    body = {"name": "sapqas1", "stage": "quality", "pool_id": qas}
    response = await api.post("/api/hosts", json=body)
    assert response.status_code == 201, response.text
    assert response.json()["stage"] == "quality" and response.json()["pool_id"] == qas

    body = {"names": ["sapqas2", "sapqas3"], "stage": "quality", "pool_id": qas}
    response = await api.post("/api/hosts/batch", json=body)
    assert response.status_code == 201, response.text
    assert [(h["stage"], h["pool_id"]) for h in response.json()] == [("quality", qas)] * 2
    listed = (await api.get(f"/api/pools/{qas}")).json()
    assert len(listed["host_ids"]) == 3

    # An unknown pool creates nothing.
    for path, body in (
        ("/api/hosts", {"name": "sapqas4", "pool_id": 99}),
        ("/api/hosts/batch", {"names": ["sapqas4", "sapqas5"], "pool_id": 99}),
    ):
        assert (await api.post(path, json=body)).status_code == 422
    names = {h["name"] for h in (await api.get("/api/hosts")).json()}
    assert "sapqas4" not in names and "sapqas5" not in names
    # The pool appears in the configuration log of the new host.
    changes = (await api.get("/api/config-changes", params={"object_type": "host"})).json()
    assert any(c["changes"].get("pool") == [None, "QAS"] for c in changes)


async def test_stage_and_pool_of_several_hosts(app, api):
    erp = await pool(api, "ERP")
    body = {"host_ids": [1, 2], "stage": "production", "pool_id": erp}
    response = await api.post("/api/hosts/settings", json=body)
    assert response.status_code == 200, response.text
    assert [(h["stage"], h["pool_id"]) for h in response.json()] == [("production", erp)] * 2

    # Left out stays as it is; null clears.
    response = await api.post("/api/hosts/settings", json={"host_ids": [1, 2], "stage": None})
    assert [(h["stage"], h["pool_id"]) for h in response.json()] == [(None, erp)] * 2
    response = await api.post("/api/hosts/settings", json={"host_ids": [2], "pool_id": None})
    assert response.json()[0]["pool_id"] is None

    # All or none.
    refused = await api.post("/api/hosts/settings", json={"host_ids": [1, 99], "stage": "quality"})
    assert refused.status_code == 404
    bad_pool = await api.post("/api/hosts/settings", json={"host_ids": [1], "pool_id": 99})
    assert bad_pool.status_code == 422
    assert (await api.get("/api/hosts/1")).json()["stage"] is None

    async with client(app, await make_user(app, "op", "operator")) as operator:
        denied = await operator.post("/api/hosts/settings", json={"host_ids": [1], "stage": None})
        assert denied.status_code == 403


async def test_stage_and_pool_of_several_systems(app, api):
    erp = await pool(api, "ERP")
    ids = [s["id"] for s in (await api.get("/api/systems")).json()][:2]
    assert len(ids) == 2
    both = {"system_ids": ids, "stage": "production", "pool_id": erp}
    response = await api.post("/api/systems/settings", json=both)
    assert response.status_code == 200, response.text
    assert [(s["stage"], s["pool_id"]) for s in response.json()] == [("production", erp)] * 2

    # Left out stays as it is; null clears.
    response = await api.post("/api/systems/settings", json={"system_ids": ids, "stage": None})
    assert [(s["stage"], s["pool_id"]) for s in response.json()] == [(None, erp)] * 2
    response = await api.post(
        "/api/systems/settings", json={"system_ids": ids[:1], "pool_id": None}
    )
    assert response.json()[0]["pool_id"] is None

    # All or none.
    for body, code in (
        ({"system_ids": [ids[0], 99], "stage": "quality"}, 404),
        ({"system_ids": ids, "stage": "quality", "pool_id": 99}, 422),
    ):
        assert (await api.post("/api/systems/settings", json=body)).status_code == code
        assert (await api.get(f"/api/systems/{ids[0]}")).json()["stage"] is None

    changes = (await api.get("/api/config-changes", params={"object_type": "system"})).json()
    assert any(c["changes"].get("stage") == [None, "production"] for c in changes)

    async with client(app, await make_user(app, "op", "operator")) as operator:
        denied = await operator.post("/api/systems/settings", json={"system_ids": ids})
        assert denied.status_code == 403
