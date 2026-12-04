"""Databases that are no instances (e.g. the MaxDB of a content server) as part of a system,
and content servers as an instance type of their own."""

from __future__ import annotations

import pytest

import test_mass
from conftest import make_user
from oslo.mock.landscape import MockDatabase
from oslo.roles import Role, instance_role, instance_type_key
from test_mass import client

pytestmark = pytest.mark.anyio

# Systems A (DEV/01), B (DEV/00), C (HDV/02); HDV runs on sapdb1.
app, api, transport = test_mass.app, test_mass.api, test_mass.transport


def test_content_server_type():
    features = "CONTENTSERVER|IGS"
    assert instance_type_key(features) == "itype.contentserver"
    # Started like an application server: after databases and central services.
    assert instance_role(features) is Role.APPLICATION


async def add_maxdb(api, landscape, *, host: str = "sapdb1", name: str = "HDV") -> dict:
    """A database the host agent lists, as for a content server (vendor ADA, type sap)."""
    database = MockDatabase(name, "sap", vendor="ADA")
    landscape.host(host).databases.append(database)
    host_id = next(h["id"] for h in (await api.get("/api/hosts")).json() if h["name"] == host)
    assert (await api.post(f"/api/hosts/{host_id}/discover")).status_code == 200
    unassigned = (await api.get("/api/databases", params={"unassigned": True})).json()
    return next(d for d in unassigned if d["name"] == name and d["type"] == "sap")


async def system(api, name: str) -> dict:
    systems = (await api.get("/api/landscape")).json()["systems"]
    return next(s for s in systems if s["name"] == name)


async def test_databases_in_systems(app, api, landscape):
    maxdb = await add_maxdb(api, landscape)
    c = await system(api, "C")
    # Suggested: the one system with instances of SID HDV; never assigned automatically.
    assert maxdb["suggested_system_id"] == c["id"] and maxdb["system_id"] is None
    assert maxdb["label"] == "HDV (MaxDB)" and maxdb["host_name"] == "sapdb1"
    assert c["databases"] == []
    # DEV has instances in two systems: no suggestion.
    dev = await add_maxdb(api, landscape, host="sapapp1", name="DEV")
    assert dev["suggested_system_id"] is None

    response = await api.post(
        f"/api/systems/{c['id']}/databases", json={"database_ids": [maxdb["id"]]}
    )
    assert response.status_code == 200, response.text
    assert [d["name"] for d in response.json()["databases"]] == ["HDV"]
    again = await api.post("/api/systems/1/databases", json={"database_ids": [maxdb["id"]]})
    assert again.status_code == 409
    missing = await api.post(f"/api/systems/{c['id']}/databases", json={"database_ids": [999]})
    assert missing.status_code == 422

    c = await system(api, "C")
    (row,) = c["databases"]
    assert row["label"] == "HDV (MaxDB)" and row["status"] == "GREEN"
    assert row["db_status"] == "RUNNING" and row["host"]["name"] == "sapdb1"
    assert row["components"] and {"name", "status", "text"} <= set(row["components"][0])
    # The instance of C is stopped in this landscape; the running database makes it mixed.
    assert [i["status"] for i in c["instances"]] == ["GRAY"] and c["status"] == "YELLOW"

    # A stopped database counts for the status of its system.
    landscape.host("sapdb1").databases[-1].running = False
    refreshed = await api.post(f"/api/systems/{c['id']}/refresh")
    assert refreshed.status_code == 200, refreshed.text
    c = await system(api, "C")
    assert c["databases"][0]["status"] == "GRAY" and c["status"] == "GRAY"
    overview = (await api.get("/api/overview")).json()
    in_overview = next(s for s in overview["systems"] if s["name"] == "C")
    assert in_overview["databases"] == [
        {"id": maxdb["id"], "label": "HDV (MaxDB)", "status": "GRAY"}
    ]

    # Recorded with the system, like instances.
    changes = (await api.get("/api/config-changes", params={"object_type": "system"})).json()
    assert any("databases" in change["changes"] for change in changes)

    # Exported with the system.
    data = (await api.post("/api/export", json={"parts": ["systems"]})).json()
    exported = next(s for s in data["systems"] if s["name"] == "C")
    assert exported["databases"] == [{"host": "sapdb1", "name": "HDV", "type": "sap"}]

    async with client(app, await make_user(app, "op", "operator")) as operator:
        body = {"database_ids": [dev["id"]]}
        assert (
            await operator.post(f"/api/systems/{c['id']}/databases", json=body)
        ).status_code == 403

    # Taken out again; deleting a system frees its databases too.
    response = await api.delete(f"/api/systems/{c['id']}/databases/{maxdb['id']}")
    assert response.status_code == 204
    assert (await system(api, "C"))["databases"] == []
    assert (await api.delete(f"/api/systems/{c['id']}/databases/{maxdb['id']}")).status_code == 422
    await api.post(f"/api/systems/{c['id']}/databases", json={"database_ids": [maxdb["id"]]})
    assert (await api.delete(f"/api/systems/{c['id']}")).status_code == 204
    unassigned = (await api.get("/api/databases", params={"unassigned": True})).json()
    assert maxdb["id"] in {d["id"] for d in unassigned}


async def test_databases_of_a_hana_instance(app, api, landscape):
    """SYSTEMDB and tenants belong to their HANA instance (found by the discovery), not to a
    system of their own."""
    listed = {d["name"]: d for d in (await api.get("/api/databases")).json()}
    c = await system(api, "C")
    (hana,) = c["instances"]
    assert listed["SYSTEMDB@HDV"]["instance_id"] == hana["id"]
    assert listed["HDV@HDV"]["instance_id"] == hana["id"]
    unassigned = {d["name"] for d in (await api.get("/api/databases?unassigned=true")).json()}
    assert not unassigned & {"SYSTEMDB@HDV", "HDV@HDV"}
    assert [d["name"] for d in hana["databases"]] == ["HDV@HDV", "SYSTEMDB@HDV"]
    assert c["databases"] == []
    body = {"database_ids": [listed["HDV@HDV"]["id"]]}
    assert (await api.post(f"/api/systems/{c['id']}/databases", json=body)).status_code == 409


def test_a_stopped_tenant_counts_for_the_system():
    from oslo.landscape import system_status
    from oslo.models import Database, Instance, System

    hana = Instance(features="HDB|HDB_WORKER", last_status="GREEN")
    hana.databases = [Database(name="SYSTEMDB@HDV", last_status="RUNNING")]
    system_ = System(name="C", instances=[hana], databases=[])
    assert system_status(system_) == "GREEN"
    hana.databases.append(Database(name="HDV@HDV", last_status="STOPPED"))
    assert system_status(system_) == "YELLOW"


async def test_create_a_system_with_a_database(app, api, landscape):
    maxdb = await add_maxdb(api, landscape)
    c = await system(api, "C")
    assert (await api.delete(f"/api/systems/{c['id']}")).status_code == 204
    body = {
        "name": "N",
        "instance_ids": [c["instances"][0]["id"]],
        "database_ids": [maxdb["id"]],
    }
    response = await api.post("/api/systems", json=body)
    assert response.status_code == 201, response.text
    assert [d["name"] for d in response.json()["databases"]] == ["HDV"]
