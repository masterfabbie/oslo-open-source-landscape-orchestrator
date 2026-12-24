"""Run an activity again that failed, failed partly or was cancelled (wish of the owner).

A single operation runs again as it was. A mass operation runs again on the targets that did
not succeed. A template either continues where it failed (steps that succeeded are left out, a
failed step on several targets repeats only the targets that did not succeed) or runs again
from the beginning. It always runs what the activity stored (operation, targets, values), not
what the definition says today; only operations of the OSLO operations bundle are taken from
the active bundle, because hosts refuse any other version.

The new activity names the old one in its options (``rerun_of``). An activity can be run again
once; after that its successor can, so finished work is not repeated by accident.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .catalog import Catalog, OperationDef
from .customops import ParameterError, parameter_values
from .customspec import CustomSpec
from .models import Activity, CustomInstance, Host, Instance, System, User
from .operations import (
    ActivityStatus,
    OperationKind,
    OperationRunner,
    TargetType,
    template_selection,
)
from .templatespec import StepSpec, TemplateSpec
from .users import has_role

RESUME = "resume"  # only what did not succeed
AGAIN = "again"  # everything
RERUN_STATUSES = (ActivityStatus.FAILED, ActivityStatus.PARTIAL, ActivityStatus.CANCELLED)


class RerunError(Exception):
    """``code`` is one of the translation keys "rerun.reason.<code>"."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class Item:
    """A step (or the operation itself) with its targets, for the question before the start."""

    label: str  # translation key of a built-in operation or name of a custom one
    targets: list[str]
    position: int | None = None


@dataclass
class Mode:
    mode: str
    runs: list[Item]
    skipped: list[Item] = field(default_factory=list)


@dataclass
class Plan:
    rerun_of: int | None = None
    # The activity that ran this one again.
    rerun_by: int | None = None
    # Why it cannot run again, a RerunError code.
    reason: str | None = None
    # Steps succeeded, but the template cannot continue: it started the systems again.
    restarted: bool = False
    modes: list[Mode] = field(default_factory=list)


@dataclass
class Progress:
    """What of a template is done, over all runs so far."""

    # position -> activity in which the step succeeded
    done: dict[int, int]
    # position -> targets left of a step that succeeded on some of its targets
    targets: dict[int, list[int]]
    restarted: bool


def _options(activity: Activity) -> dict:
    return json.loads(activity.options or "{}")


async def successor(session: AsyncSession, activity_id: int) -> int | None:
    """The activity that ran ``activity_id`` again."""
    # Quotes inside values are escaped in JSON, so only the key itself matches.
    key = f'%"rerun_of": {activity_id}'
    return await session.scalar(
        select(Activity.id)
        .where(
            Activity.id > activity_id,
            Activity.parent_id.is_(None),
            or_(Activity.options.like(key + ",%"), Activity.options.like(key + "}%")),
        )
        .order_by(Activity.id)
        .limit(1)
    )


async def _load(session: AsyncSession, activity_id: int) -> Activity:
    activity = await session.scalar(
        select(Activity)
        .where(Activity.id == activity_id)
        .options(selectinload(Activity.children), selectinload(Activity.entries))
        .execution_options(populate_existing=True)
    )
    if activity is None:
        raise RerunError("missing", "Activity not found")
    return activity


async def remaining_targets(session: AsyncSession, mass: Activity) -> list[int]:
    """Targets of a mass operation that did not succeed, in their order."""
    options = _options(mass)
    column = {
        TargetType.SYSTEM: Activity.system_id,
        TargetType.INSTANCE: Activity.instance_id,
        TargetType.HOST: Activity.host_id,
    }[TargetType(options["target_type"])]
    done = set(
        await session.scalars(
            select(column).where(
                Activity.parent_id == mass.id, Activity.status == ActivityStatus.SUCCEEDED
            )
        )
    )
    return [target for target in options["targets"] if target not in done]


async def template_progress(session: AsyncSession, activity: Activity) -> Progress:
    options = _options(activity)
    before = options.get("resume") or {}
    done = {int(p): run for p, run in before.get("done", {}).items()}
    targets = {int(p): ids for p, ids in before.get("targets", {}).items()}
    children = {child.id: child for child in activity.children}
    of_steps = set()
    for entry in activity.entries:
        if entry.event != "step" or not entry.data:
            continue
        data = json.loads(entry.data) if isinstance(entry.data, str) else entry.data
        child = children.get(int(data.get("activity", 0)))
        if child is None:
            continue
        of_steps.add(child.id)
        position = int(entry.subject)
        if child.status == ActivityStatus.SUCCEEDED:
            done[position] = child.id
        elif child.target_type == TargetType.MASS:
            if left := await remaining_targets(session, child):
                targets[position] = left
            else:
                done[position] = child.id
    # A child that belongs to no step is the start after a failed step (on_error
    # stop_and_start): the steps done before no longer describe the state of the systems.
    # Activities from before the "step" entries end up here too, and run only as a whole.
    return Progress(done, targets, restarted=bool(children.keys() - of_steps))


def _definition(catalog: Catalog, kind: str, custom: CustomSpec | None) -> OperationDef:
    """Today's definition of an operation, for its role."""
    if custom is None:
        found = catalog.get(kind.lower())
    elif custom.bundle_version is not None:
        found = next(
            (
                op
                for op in catalog.steps()
                if op.custom
                and op.custom.bundle_version is not None
                and op.custom.agent_operation == custom.agent_operation
            ),
            None,
        )
    else:
        found = next(
            (
                op
                for op in catalog.steps()
                if op.custom and op.custom.bundle_version is None and op.custom.id == custom.id
            ),
            None,
        )
    if found is None:
        raise RerunError("operation", f"The operation {custom.name if custom else kind} is gone")
    return found


def _current(
    definition: OperationDef, custom: CustomSpec, values: dict[str, str]
) -> tuple[CustomSpec, dict[str, str]]:
    """The stored operation and values; of the bundle, the operation of the active one."""
    if custom.bundle_version is None or definition.custom is None:
        return custom, values
    given = {name.removeprefix("PARAM-"): value for name, value in values.items()}
    try:
        return definition.custom, parameter_values(definition.custom, given)
    except ParameterError as exc:
        raise RerunError("values", f"{custom.name}: {exc}") from exc


def _allow(user: User, *definitions: OperationDef) -> None:
    for definition in definitions:
        if not has_role(user, definition.role):
            raise RerunError("role", f"Requires the role {definition.role}")


async def _labels(session: AsyncSession, target_type: str, ids: list[int]) -> list[str]:
    if target_type == TargetType.SYSTEM:
        rows = await session.execute(select(System.id, System.name).where(System.id.in_(ids)))
        names = dict(rows.all())
    elif target_type == TargetType.HOST:
        rows = await session.execute(select(Host.id, Host.name).where(Host.id.in_(ids)))
        names = dict(rows.all())
    elif target_type == TargetType.CUSTOM_INSTANCE:
        rows = await session.scalars(select(CustomInstance).where(CustomInstance.id.in_(ids)))
        names = {c.id: c.label for c in rows}
    else:
        rows = await session.scalars(
            select(Instance)
            .where(Instance.id.in_(ids))
            .options(selectinload(Instance.sid), selectinload(Instance.host))
        )
        names = {i.id: f"{i.label} ({i.host.name})" for i in rows}
    if any(i not in names for i in ids):
        raise RerunError("target", "A target of the activity no longer exists")
    return [names[i] for i in ids]


def _single_target(activity: Activity) -> int:
    target = {
        TargetType.SYSTEM: activity.system_id,
        TargetType.INSTANCE: activity.instance_id,
        TargetType.HOST: activity.host_id,
        TargetType.CUSTOM_INSTANCE: _options(activity).get("custom_instance_id"),
    }[TargetType(activity.target_type)]
    if target is None:
        raise RerunError("target", "The target of the activity no longer exists")
    return target


async def _prepare(
    session: AsyncSession,
    runner: OperationRunner,
    catalog: Catalog,
    activity: Activity,
    user: User,
    plan: Plan,
) -> dict[str, Callable]:
    """Fills ``plan.modes`` and returns for each mode the call that submits it."""
    if activity.parent_id is not None:
        raise RerunError("part", "Run the whole activity again, not a part of it")
    if activity.status not in RERUN_STATUSES:
        raise RerunError("status", "Only a failed or cancelled activity can run again")
    if plan.rerun_by is not None:
        raise RerunError("again", f"Activity {plan.rerun_by} already ran it again")
    if activity.kind == OperationKind.TEMPLATE:
        return await _prepare_template(session, runner, catalog, activity, user, plan)

    options = _options(activity)
    kind = OperationKind(activity.kind)
    custom = CustomSpec.from_dict(options["custom"]) if options.get("custom") else None
    definition = _definition(catalog, kind, custom)
    _allow(user, definition)
    if not definition.standalone:
        raise RerunError("operation", "The operation no longer runs on its own")
    values = options.get("parameters", {})
    if custom is not None:
        custom, values = _current(definition, custom, values)
    common = {"requested_by": user.username, "rerun_of": activity.id}
    timeout = activity.timeout_seconds

    if activity.target_type == TargetType.MASS:
        target_type = TargetType(options["target_type"])
        left = await remaining_targets(session, activity)
        if not left:
            raise RerunError("nothing", "All targets succeeded")
        done = [target for target in options["targets"] if target not in left]
        label = custom.name if custom else definition.label_key(target_type)
        try:
            skipped = [Item(label, await _labels(session, target_type, done))] if done else []
        except RerunError:  # a target that succeeded was deleted since; it is not needed
            skipped = []
        runs = [Item(label, await _labels(session, target_type, left))]
        plan.modes = [Mode(RESUME, runs, skipped)]
        return {
            RESUME: lambda: runner.submit_mass(
                session,
                kind,
                target_type,
                left,
                parallel=options["parallel"],
                stop_on_error=options["stop_on_error"],
                timeout_seconds=timeout,
                custom=custom,
                parameters=values if custom else None,
                **common,
            )
        }

    target_type = TargetType(activity.target_type)
    target = _single_target(activity)
    label = custom.name if custom else definition.label_key(target_type)
    plan.modes = [Mode(AGAIN, [Item(label, await _labels(session, target_type, [target]))])]
    if custom is not None:
        return {
            AGAIN: lambda: runner.submit_custom(
                session, custom, target_type, target, values, timeout, **common
            )
        }
    submit = {
        TargetType.SYSTEM: runner.submit_system,
        TargetType.INSTANCE: runner.submit_instance,
        TargetType.HOST: runner.submit_host,
        TargetType.CUSTOM_INSTANCE: runner.submit_custom_instance,
    }[target_type]
    return {AGAIN: lambda: submit(session, target, kind, timeout, **common)}


async def _prepare_template(
    session: AsyncSession,
    runner: OperationRunner,
    catalog: Catalog,
    activity: Activity,
    user: User,
    plan: Plan,
) -> dict[str, Callable]:
    options = _options(activity)
    spec = TemplateSpec.from_dict(options["template"])
    template = next((op for op in catalog.all() if op.template and op.template.id == spec.id), None)
    if template is None:
        raise RerunError("operation", f"The template {spec.name} no longer exists")
    _allow(user, template)
    if not template.standalone:
        raise RerunError("operation", "The template no longer runs on its own")
    values: dict[str, dict[str, str]] = dict(options.get("values", {}))
    steps: list[StepSpec] = []
    for step in spec.steps:
        definition = _definition(catalog, step.kind, step.custom)
        _allow(user, definition)
        if step.custom is not None:
            key = str(step.position)
            custom, checked = _current(definition, step.custom, values.get(key, {}))
            step = replace(step, custom=custom)
            values[key] = checked
        steps.append(step)
    steps.sort(key=lambda s: s.position)
    spec = replace(spec, steps=tuple(steps))
    selection = template_selection(activity, spec)
    if spec.selection:
        await _labels(session, spec.selection, selection)

    async def item(step: StepSpec, only: list[int] | None = None) -> Item:
        ids = list(step.targets) or selection
        await _labels(session, step.target_type, ids)
        label = step.label_key()
        return Item(label, await _labels(session, step.target_type, only or ids), step.position)

    progress = await template_progress(session, activity)
    submits: dict[str, Callable] = {}

    def submit(resume: dict | None) -> Callable:
        return lambda: runner.submit_template(
            session, spec, selection, values, user.username, rerun_of=activity.id, resume=resume
        )

    started = bool(progress.done or progress.targets)
    plan.restarted = progress.restarted and started
    left = [s for s in steps if s.position not in progress.done]
    if started and not progress.restarted and left:
        skipped = []
        for step in steps:
            if step.position in progress.done:
                try:
                    skipped.append(await item(step))
                except RerunError:  # deleted since; the step is done and does not need it
                    skipped.append(Item(step.label_key(), [], step.position))
        runs = [await item(step, progress.targets.get(step.position)) for step in left]
        plan.modes.append(Mode(RESUME, runs, skipped))
        submits[RESUME] = submit(
            {
                "done": {str(p): run for p, run in progress.done.items()},
                "targets": {str(p): ids for p, ids in progress.targets.items()},
            }
        )
    try:
        plan.modes.append(Mode(AGAIN, [await item(step) for step in steps]))
        submits[AGAIN] = submit(None)
    except RerunError:
        # A target of a finished step is gone: only continuing is left.
        if not submits:
            raise
    return submits


async def rerun_plan(
    session: AsyncSession,
    runner: OperationRunner,
    catalog: Catalog,
    activity_id: int,
    user: User,
) -> Plan:
    """What running the activity again would do; ``reason`` says why it is not possible."""
    activity = await _load(session, activity_id)
    plan = Plan(
        rerun_of=_options(activity).get("rerun_of"),
        rerun_by=await successor(session, activity_id),
    )
    try:
        await _prepare(session, runner, catalog, activity, user, plan)
    except RerunError as exc:
        plan.modes = []
        plan.reason = exc.code
    return plan


async def rerun(
    session: AsyncSession,
    runner: OperationRunner,
    catalog: Catalog,
    activity_id: int,
    mode: str,
    user: User,
) -> Activity:
    """Run the activity again; errors of the submission (e.g. a busy system) pass through."""
    # Two clicks at the same time must not start it twice.
    async with runner.rerun_lock:
        activity = await _load(session, activity_id)
        plan = Plan(rerun_by=await successor(session, activity_id))
        submits = await _prepare(session, runner, catalog, activity, user, plan)
        if mode not in submits:
            raise RerunError("mode", f"The activity cannot run again as {mode}")
        return await submits[mode]()
