"""Running failed, partly failed and cancelled activities again (rerun.py)."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import replace

import pytest

import test_mass
from conftest import hold_activities, make_user
from oslo.catalog import OperationDef
from oslo.customspec import CustomSpec, ParameterSpec
from oslo.operations import OperationKind, TargetType
from oslo.rerun import RerunError, _current
from oslo.users import Role
from test_custom import OSLO_TEST
from test_mass import client, log, run_mass
from test_templates import SYSTEM_LO_TEST, chain, define, run

pytestmark = pytest.mark.anyio

# Systems A (DEV/01), B (DEV/00) on sapapp1 (host 1), C (HDV/02) on sapdb1 (host 2).
app, api, transport = test_mass.app, test_mass.api, test_mass.transport


@contextmanager
def unreachable(transport, port: int = 11128):
    """The host agent of sapdb1 does not answer."""
    agent = transport._transports[port]
    transport.remove_port(port)
    try:
        yield
    finally:
        transport._transports[port] = agent


async def plan(api, activity_id: int) -> dict:
    response = await api.get(f"/api/activities/{activity_id}/rerun")
    assert response.status_code == 200, response.text
    return response.json()


async def rerun(app, api, activity_id: int, mode: str) -> dict:
    return await run(app, api, f"/api/activities/{activity_id}/rerun", {"mode": mode})


def modes(data: dict) -> dict[str, dict]:
    return {m["mode"]: m for m in data["modes"]}


async def test_single_operation(app, api, transport):
    with unreachable(transport):
        failed = await run(app, api, "/api/instances/3/start?timeout=77")
    assert failed["status"] == "FAILED"
    data = await plan(api, failed["id"])
    assert data["reason"] is None and list(modes(data)) == ["again"]
    assert data["modes"][0]["runs"] == [
        {"position": None, "label": "op.start", "targets": ["HDV/02 (sapdb1)"]}
    ]
    refused = await api.post(f"/api/activities/{failed['id']}/rerun", json={"mode": "resume"})
    assert refused.status_code == 409

    async with client(app, await make_user(app, "op", "operator")) as operator:
        again = await rerun(app, operator, failed["id"], "again")
    assert again["status"] == "SUCCEEDED"
    assert (again["kind"], again["instance_id"], again["timeout_seconds"]) == ("START", 3, 77)
    assert again["requested_by"] == "op" and again["options"]["rerun_of"] == failed["id"]

    # Only once, and nothing that succeeded.
    first, second = await plan(api, failed["id"]), await plan(api, again["id"])
    assert (first["reason"], first["rerun_by"]) == ("again", again["id"])
    assert (second["reason"], second["rerun_of"]) == ("status", failed["id"])
    for activity in (failed, again):
        body = {"mode": "again"}
        response = await api.post(f"/api/activities/{activity['id']}/rerun", json=body)
        assert response.status_code == 409
    assert (await api.get("/api/activities/9999/rerun")).status_code == 404
    assert (await api.post("/api/activities/9999/rerun", json={"mode": "again"})).status_code == 404


async def test_custom_operation_keeps_its_values_and_needs_its_role(app, api, landscape):
    created = await api.post("/api/custom-operations", json=OSLO_TEST)
    values = {"A": "x1", "RC": "3", "SLEEP": "1"}
    failed = await run(app, api, "/api/instances/1/operations/oslo_test", {"parameters": values})
    assert failed["status"] == "FAILED"
    stricter = OSLO_TEST | {"role": "admin"}
    path = f"/api/custom-operations/{created.json()['id']}"
    assert (await api.put(path, json=stricter)).status_code == 200
    async with client(app, await make_user(app, "op", "operator")) as operator:
        assert (await plan(operator, failed["id"]))["reason"] == "role"
        denied = await operator.post(
            f"/api/activities/{failed['id']}/rerun", json={"mode": "again"}
        )
        assert denied.status_code == 403
    async with client(app, await make_user(app, "view", "viewer")) as viewer:
        denied = await viewer.post(f"/api/activities/{failed['id']}/rerun", json={"mode": "again"})
        assert denied.status_code == 403
    again = await rerun(app, api, failed["id"], "again")
    assert again["options"]["parameters"] == failed["options"]["parameters"]

    # Two requests at the same time start it once.
    path_again = f"/api/activities/{again['id']}/rerun"
    both = await asyncio.gather(*(api.post(path_again, json={"mode": "again"}) for _ in "ab"))
    assert sorted(r.status_code for r in both) == [202, 409]
    last = next(r.json()["id"] for r in both if r.status_code == 202)
    await app.state.runner.wait(last)

    assert (await api.delete(path)).status_code == 204
    assert (await plan(api, last))["reason"] == "operation"


async def test_mass_operation_repeats_what_did_not_succeed(app, api, transport):
    with unreachable(transport):
        partial = await run_mass(
            app,
            api,
            operation="start",
            target_type="INSTANCE",
            target_ids=[3, 1, 2],
            parallel=2,
        )
        assert partial["status"] == "PARTIAL"
        data = await plan(api, partial["id"])
        [mode] = data["modes"]
        assert mode["mode"] == "resume"
        assert mode["runs"][0]["targets"] == ["HDV/02 (sapdb1)"]
        assert len(mode["skipped"][0]["targets"]) == 2
        child = partial["children"][0]["id"]
        assert (await plan(api, child))["reason"] == "part"
        # Still failing: the next attempt starts from the second activity.
        second = await rerun(app, api, partial["id"], "resume")
        assert second["status"] == "FAILED"
    third = await rerun(app, api, second["id"], "resume")
    assert third["status"] == "SUCCEEDED" and third["target_type"] == "MASS"
    assert [c["target_label"] for c in third["children"]] == ["HDV/02"]
    assert third["options"]["parallel"] == 2 and third["options"]["targets"] == [3]

    # The success of the last run settles the whole chain in "needs attention".
    attention = (await api.get("/api/overview")).json()["attention"]
    assert "failed_activities" not in [item["rule"] for item in attention]


async def test_skipped_targets_run_too(app, api, transport):
    with unreachable(transport):
        halted = await run_mass(
            app,
            api,
            operation="start",
            target_type="SYSTEM",
            target_ids=[1, 3],
            stop_on_error=True,
        )
    assert halted["status"] == "FAILED"
    again = await rerun(app, api, halted["id"], "resume")
    assert again["status"] == "SUCCEEDED"
    assert {c["target_label"] for c in again["children"]} == {"A", "C"}


def discover(*hosts: int, **extra) -> dict:
    return {"operation": "discover", "target_type": "HOST", "targets": list(hosts)} | extra


async def test_template_continues_at_the_failed_step(app, api, transport):
    body = chain(discover(1), discover(1, 2), discover(2), role="configurator")
    template = await define(api, body)
    with unreachable(transport):
        failed = await run(app, api, f"/api/templates/{template['id']}/run")
        assert failed["status"] == "FAILED"
        data = modes(await plan(api, failed["id"]))
        assert list(data) == ["resume", "again"]
        assert [i["position"] for i in data["resume"]["skipped"]] == [1]
        assert [(i["position"], i["targets"]) for i in data["resume"]["runs"]] == [
            (2, ["sapdb1"]),
            (3, ["sapdb1"]),
        ]
        assert [i["position"] for i in data["again"]["runs"]] == [1, 2, 3]
        # Fails again at the same step: what was done before stays done.
        second = await rerun(app, api, failed["id"], "resume")
        assert second["status"] == "FAILED"
        assert [c["target_label"] for c in second["children"]] == ["sapdb1"]

    # Changing the template does not change what continues.
    changed = await api.put(
        f"/api/templates/{template['id']}", json=chain(discover(1), name="New", role="configurator")
    )
    assert changed.status_code == 200, changed.text
    third = await rerun(app, api, second["id"], "resume")
    assert third["status"] == "SUCCEEDED", third
    assert [c["target_label"] for c in third["children"]] == ["sapdb1", "sapdb1"]
    done = [e for e in third["entries"] if e["event"] == "step_done"]
    first_step = failed["children"][0]["id"]
    assert [e["message"] for e in done] == [
        f"Step 1/3: Discovery: left out, succeeded in activity {first_step}"
    ]


async def test_template_from_the_beginning(app, api, transport):
    template = await define(api, chain(discover(1), discover(2), role="configurator"))
    with unreachable(transport):
        failed = await run(app, api, f"/api/templates/{template['id']}/run")
    again = await rerun(app, api, failed["id"], "again")
    assert again["status"] == "SUCCEEDED" and len(again["children"]) == 2
    assert "resume" not in again["options"]

    # Nothing done yet: only from the beginning.
    with unreachable(transport, 1128):
        failed = await run(app, api, f"/api/templates/{template['id']}/run")
    assert list(modes(await plan(api, failed["id"]))) == ["again"]
    assert (await api.delete(f"/api/templates/{template['id']}")).status_code == 204
    assert (await plan(api, failed["id"]))["reason"] == "operation"


async def test_order_is_kept_across_steps_that_are_done(app, api, transport):
    """1 fails and the template goes on; 2 succeeds; 3 (after 2) fails. Continuing runs 1,
    then 3, never both at once, although 2 in between is done."""
    steps = [
        discover(2, on_error="continue"),
        discover(1),
        {"operation": "start", "target_type": "INSTANCE", "targets": [3]},
    ]
    template = await define(api, chain(*steps, role="configurator"))
    with unreachable(transport):
        failed = await run(app, api, f"/api/templates/{template['id']}/run")
    assert [c["status"] for c in failed["children"]] == ["FAILED", "SUCCEEDED", "FAILED"]
    again = await rerun(app, api, failed["id"], "resume")
    assert again["status"] == "SUCCEEDED"
    messages = log(again)
    assert messages.index("Step 3/3: Start") > messages.index("Step 1/3: Discovery succeeded")
    assert [c["kind"] for c in again["children"]] == ["DISCOVER", "START"]


async def test_no_continuing_after_the_systems_were_started_again(app, api):
    await api.post("/api/custom-operations", json=SYSTEM_LO_TEST)
    failing = {"operation": "oslo_test", "parameters": {"RC": "3", "SLEEP": "1"}}
    await define(api, chain("stop", failing | {"on_error": "stop_and_start"}, "start"))
    failed = await run(app, api, "/api/systems/1/operations/kernel_update")
    data = await plan(api, failed["id"])
    assert data["restarted"] is True and list(modes(data)) == ["again"]
    refused = await api.post(f"/api/activities/{failed['id']}/rerun", json={"mode": "resume"})
    assert refused.status_code == 409
    again = await rerun(app, api, failed["id"], "again")
    assert [c["kind"] for c in again["children"]] == ["STOP", "CUSTOM", "START"]


async def test_cancelled_template_on_a_selection(app, api):
    await define(api, chain("stop", "start"))  # stopped already: the first step ends at once
    gate = hold_activities(app)
    started = (await api.post("/api/systems/1/operations/kernel_update", json={})).json()["id"]
    for _ in range(2000):
        children = (await api.get(f"/api/activities/{started}")).json()["children"]
        if len(children) == 2 and children[1]["status"] == "RUNNING":
            break
        await asyncio.sleep(0)
    assert (await plan(api, started))["reason"] == "status"  # still running
    cancelled = (await api.post(f"/api/activities/{started}/cancel")).json()
    assert cancelled["status"] == "CANCELLED"
    gate.set()
    again = await rerun(app, api, started, "resume")
    assert again["status"] == "SUCCEEDED"
    assert (again["target_type"], again["target_label"]) == ("SYSTEM", "A")
    assert [c["kind"] for c in again["children"]] == ["START"]


async def test_busy_and_deleted_targets(app, api, transport):
    with unreachable(transport):
        failed = await run(app, api, "/api/instances/3/start")
        system = await run(app, api, "/api/systems/3/start")
    gate = hold_activities(app)
    other = (await api.post("/api/systems/3/start")).json()["id"]
    path = f"/api/activities/{failed['id']}/rerun"
    busy = await api.post(path, json={"mode": "again"})
    assert busy.status_code == 409 and "still running" in busy.json()["detail"]
    gate.set()
    await app.state.runner.wait(other)
    assert (await plan(api, failed["id"]))["reason"] is None  # a refused start does not count

    for dependent in (1, 2):
        await api.put(f"/api/systems/{dependent}/dependencies", json={"depends_on": []})
    assert (await api.delete("/api/systems/3")).status_code == 204
    assert (await plan(api, system["id"]))["reason"] == "target"


def test_operations_of_the_bundle_come_from_the_active_bundle():
    parameter = ParameterSpec("MODE", "Mode", "STRING", False, None, None, None)
    old = CustomSpec(
        0, "T", None, "oslo_x", "HOST", (), "parallel", 60, (parameter,), bundle_version="1"
    )
    new = replace(old, bundle_version="2")

    def definition(spec):
        return OperationDef(
            "oslo.x", OperationKind.CUSTOM, frozenset({TargetType.HOST}), Role.OPERATOR, custom=spec
        )

    assert _current(definition(new), old, {"PARAM-MODE": "a"}) == (new, {"PARAM-MODE": "a"})
    # A parameter the new version requires has no value in the old run.
    required = replace(new, parameters=(replace(parameter, name="NEW", required=True),))
    with pytest.raises(RerunError, match="NEW"):
        _current(definition(required), old, {"PARAM-MODE": "a"})
    # Own operations run as they were stored.
    own = replace(old, id=4, bundle_version=None)
    assert _current(definition(replace(own, name="Changed")), own, {})[0] is own
