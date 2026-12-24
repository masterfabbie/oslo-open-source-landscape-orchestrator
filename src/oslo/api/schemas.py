"""Request and response models of the REST API. Passwords are never returned."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1)


class HostCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    address: str | None = Field(default=None, min_length=1, max_length=255)
    hostagent_port: int | None = Field(default=None, ge=1, le=65535)
    https: bool = False
    verify_tls: bool = True
    verify_hostname: bool = True
    sapcontrol_port_offset: int = Field(default=0, ge=0, le=15000)
    username: str | None = Field(default=None, min_length=1, max_length=255)
    password: str | None = Field(default=None, min_length=1)
    # Set right away, so new hosts need no second step (also for several at once).
    stage: Stage | None = None
    pool_id: int | None = None


class HostBatchCreate(BaseModel):
    """Several hosts with the same connection data; each host's address is its name."""

    names: list[str] = Field(min_length=1, max_length=100)
    hostagent_port: int | None = Field(default=None, ge=1, le=65535)
    https: bool = False
    verify_tls: bool = True
    verify_hostname: bool = True
    sapcontrol_port_offset: int = Field(default=0, ge=0, le=15000)
    username: str | None = Field(default=None, min_length=1, max_length=255)
    password: str | None = Field(default=None, min_length=1)
    # Set right away, so new hosts need no second step (also for several at once).
    stage: Stage | None = None
    pool_id: int | None = None


class HostsSettings(BaseModel):
    """Stage and pool of several hosts at once; a field left out stays unchanged, null
    clears it."""

    host_ids: list[int] = Field(min_length=1, max_length=500)
    stage: Stage | None = None
    pool_id: int | None = None


class SystemsSettings(BaseModel):
    """Stage and pool of several systems at once; a field left out stays unchanged, null
    clears it."""

    system_ids: list[int] = Field(min_length=1, max_length=500)
    stage: Stage | None = None
    pool_id: int | None = None


class HostUpdate(BaseModel):
    """Connection data; omitted fields stay unchanged. hostagent_port 0 means the default."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    address: str | None = Field(default=None, min_length=1, max_length=255)
    hostagent_port: int | None = Field(default=None, ge=0, le=65535)
    https: bool | None = None
    verify_tls: bool | None = None
    verify_hostname: bool | None = None
    sapcontrol_port_offset: int | None = Field(default=None, ge=0, le=15000)


class InstanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    host_id: int
    sid_id: int
    sid: str = Field(validation_alias=AliasChoices("sid_name", "sid"))
    # None while the instance is not assigned to a system.
    system_id: int | None
    number: str
    # SID/number, with the instance hostname if SID/number exist on several hosts.
    label: str
    # database, central, application or agent; agents are left out of system operations.
    role: str
    hostname: str
    sap_version_info: str | None
    features: str | None
    # Translation key of the instance type, e.g. "itype.abap".
    type_key: str | None = None
    start_priority: str | None
    last_status: str
    status_checked_at: datetime | None


class InstanceListOut(InstanceOut):
    # For an unassigned instance: the system that already holds instances of its SID.
    suggested_system_id: int | None = None


class DatabaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    host_id: int
    name: str
    type: str
    instance_name: str | None
    vendor: str | None
    release: str | None
    last_status: str
    status_checked_at: datetime | None
    # Like instances: the system it belongs to (None: unassigned).
    system_id: int | None = None
    # Part of an instance (HANA SYSTEMDB and tenants), set by the discovery.
    instance_id: int | None = None
    label: str = ""


class DatabaseListOut(DatabaseOut):
    host_name: str = ""
    # For an unassigned database: the one system with instances of a SID of its name.
    suggested_system_id: int | None = None


class CustomInstanceOut(BaseModel):
    """A service or container started and stopped through oslo_unit (custom instance)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    host_id: int
    system_id: int | None
    kind: str
    target: str
    role: str = Field(validation_alias=AliasChoices("role_name", "role"))
    start_priority: str | None
    description: str | None
    last_status: str
    unit_status: str | None
    status_checked_at: datetime | None
    label: str = ""


class CustomInstanceListOut(CustomInstanceOut):
    host_name: str = ""
    system_name: str | None = None


class CustomInstanceIn(BaseModel):
    name: str = Field(max_length=64)
    host_id: int
    kind: Literal["service", "container"]
    target: str = Field(max_length=255)
    role: Literal["database", "central", "application"] = "application"
    start_priority: str | None = Field(default=None, max_length=16)
    description: str | None = Field(default=None, max_length=2000)
    system_id: int | None = None


class AllowedUnitOut(BaseModel):
    kind: str
    target: str
    status: str
    # The custom instance already defined for it, if any.
    custom_instance_id: int | None = None


class DatabaseIds(BaseModel):
    database_ids: list[int] = Field(min_length=1, max_length=200)


class HostOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    address: str
    hostagent_port: int | None
    https: bool
    verify_tls: bool
    verify_hostname: bool
    sapcontrol_port_offset: int
    username: str | None
    has_credentials: bool
    os_name: str | None
    os_version: str | None
    # From /etc/os-release (OSLO operations bundle), e.g. "SUSE Linux Enterprise Server 15 SP6".
    os_pretty_name: str | None = None
    cpu_count: int | None
    memory_kb: int | None
    reachable: bool | None
    last_error: str | None
    last_discovery_at: datetime | None
    # E.g. "7.22 PL72", read at the last discovery.
    hostagent_version: str | None
    # E.g. ["dev", "sla=1"].
    tags: list[str] = Field(validation_alias=AliasChoices("tag_list", "tags"))
    # The OSLO operations on the host, read at the last discovery (bundles.py).
    bundle_version: str | None = None
    bundle_integrity: str | None = None
    bundle_checked_at: datetime | None = None
    # Like systems: stage (context parameter OSLO_STAGE) and pool.
    stage: str | None = None
    pool_id: int | None = None


class HostDetail(HostOut):
    instances: list[InstanceOut]
    databases: list[DatabaseOut]


class CertificateOut(BaseModel):
    """A certificate as read from PEM text or from a host."""

    subject: str
    issuer: str
    fingerprint: str
    not_before: datetime
    not_after: datetime
    self_signed: bool
    expired: bool


class HostCertificateOut(CertificateOut):
    pem: str
    # Id of the trusted certificate with the same fingerprint, if any.
    trusted_id: int | None


class TrustedCertificateIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    pem: str = Field(min_length=1, max_length=64_000)


class TrustedCertificateOut(CertificateOut):
    id: int
    name: str
    pem: str
    created_at: datetime
    created_by: str | None


class SidOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    username: str | None
    has_credentials: bool


class SystemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    tags: list[str] = Field(validation_alias=AliasChoices("tag_list", "tags"))
    pool_id: int | None
    stage: str | None = None
    depends_on_ids: list[int]
    required_by_ids: list[int]
    instances: list[InstanceOut]
    databases: list[DatabaseOut] = []
    custom_instances: list[CustomInstanceOut] = []


class DiscoveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    instances_added: list[str]
    instances_updated: list[str]
    instances_missing: list[str]
    databases_added: list[str]
    databases_updated: list[str]
    databases_missing: list[str]
    warnings: list[str]


class ActivityLogEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    timestamp: datetime
    level: str
    message: str
    # For the timeline: request_start, request_stop, status or op_started; the instance or
    # host the line is about; for status the status per instance label.
    event: str | None = None
    subject: str | None = None
    data: dict[str, str] | None = None

    @field_validator("data", mode="before")
    @classmethod
    def _parse_data(cls, value: object) -> object:
        return json.loads(value) if isinstance(value, str) else value


class ActivityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    target_type: str
    target_label: str
    requested_by: str | None
    system_id: int | None
    instance_id: int | None
    host_id: int | None
    # The mass operation this activity belongs to.
    parent_id: int | None
    status: str
    timeout_seconds: int
    error: str | None
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RerunItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # Position of a step in its template.
    position: int | None
    # Translation key ("op.stop_system") or the name of a custom operation.
    label: str
    targets: list[str]


class RerunModeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # resume: only what did not succeed; again: everything.
    mode: str
    runs: list[RerunItemOut]
    skipped: list[RerunItemOut]


class RerunPlanOut(BaseModel):
    """What running an activity again would do."""

    model_config = ConfigDict(from_attributes=True)

    rerun_of: int | None
    rerun_by: int | None
    # Why it is not possible (see rerun.py); then there are no modes.
    reason: str | None
    # The template cannot continue because it started the systems again after the failure.
    restarted: bool
    modes: list[RerunModeOut]


class RerunIn(BaseModel):
    mode: Literal["resume", "again"]


class BundleSettingsIn(BaseModel):
    public_key: str = Field(default="", max_length=2000)
    base_url: str = Field(default="", max_length=255)
    ca_path: str = Field(default="", max_length=255)


class BundleUploadIn(BaseModel):
    """A bundle file (oslo-bundle build), base64."""

    data: str = Field(max_length=7_000_000)


class TlsNamesIn(BaseModel):
    """Host names and IP addresses of OSLO for a certificate."""

    names: list[str] = Field(default_factory=list, max_length=20)
    ips: list[str] = Field(default_factory=list, max_length=20)
    days: int = Field(default=730, ge=1, le=3650)


class TlsCertificateIn(BaseModel):
    pem: str = Field(max_length=64_000)


class ConfigChangeOut(BaseModel):
    """An entry of the configuration log: ``changes`` maps a field to [old, new]."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    changed_at: datetime
    username: str | None
    object_type: str
    object_id: int | None
    object_name: str
    action: str
    changes: dict[str, list]

    @field_validator("changes", mode="before")
    @classmethod
    def _parse(cls, value: object) -> object:
        return json.loads(value) if isinstance(value, str) else value


class ConfigLogSettings(BaseModel):
    retention_days: int = Field(ge=1, le=3650)


class StepOut(BaseModel):
    """An activity that does the work itself, with its top-level activity."""

    id: int
    activity_id: int
    kind: str
    target_type: str
    target_label: str
    status: str
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ActivityDetail(ActivityOut):
    entries: list[ActivityLogEntryOut]
    # Children of a mass operation.
    children: list[ActivityOut]
    # Settings: of a mass operation (parallel, stop_on_error, targets) or of a custom
    # operation (custom: its definition, parameters: the values passed).
    options: dict | None = None

    @field_validator("options", mode="before")
    @classmethod
    def _parse_options(cls, value: object) -> object:
        return json.loads(value) if isinstance(value, str) else value


class ParameterDef(BaseModel):
    """A parameter of a custom operation; passed to the host agent as PARAM-<name>."""

    name: str = Field(pattern=r"^[A-Z0-9][A-Z0-9_]{0,63}$")
    label: str = Field(min_length=1, max_length=128)
    type: Literal["STRING", "INTEGER", "BOOLEAN"] = "STRING"
    required: bool = False
    default: str | None = Field(default=None, max_length=255)
    # Regular expression a string must match completely; empty: [A-Za-z0-9._-]*
    pattern: str | None = Field(default=None, max_length=255)
    help: str | None = None


class OperationOut(BaseModel):
    key: str
    name: str | None = None
    targets: list[str]
    role: str
    mass: bool
    custom: bool = False
    # Locks its target (custom operations can lock nothing, e.g. reading logs).
    locks: bool = True
    # False: only as a step of an operation template.
    standalone: bool = True
    parameters: list[ParameterDef] = []
    category: str = ""
    # Operations of the OSLO operations bundle: names per language.
    bundle: bool = False
    names: dict[str, str] = {}


class BundleOperationOut(BaseModel):
    """An operation of the active bundle with the admin's changes."""

    key: str
    names: dict[str, str]
    descriptions: dict[str, str]
    agent_operation: str
    target: str
    category: str
    # Declared by the bundle; the admin can only require a higher one.
    bundle_role: str
    role: str
    hidden: bool


class BundleOperationIn(BaseModel):
    hidden: bool = False
    role: Literal["operator", "configurator", "admin"] | None = None


class CustomOperationIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    name: str = Field(min_length=1, max_length=128)
    description: str | None = None
    # "Name:" of the configuration file in operations.d of the host agent.
    agent_operation: str = Field(min_length=1, max_length=128)
    target: Literal["INSTANCE", "SYSTEM", "HOST"]
    instance_types: list[str] = []
    ordering: Literal["parallel", "roles", "sequential"] = "parallel"
    role: Literal["viewer", "operator", "configurator", "admin"] = "configurator"
    mass: bool = True
    # Locks the instance, system or host like start and stop; off for read-only scripts.
    locks: bool = True
    # False: only as a step of an operation template, not in menus or the landscape.
    standalone: bool = True
    timeout_seconds: int = Field(default=600, ge=10, le=86400)
    parameters: list[ParameterDef] = Field(default=[], max_length=50)
    # Menu in the landscape, e.g. "Automation/Kernel" (at most two levels); empty: "More".
    category: str = Field(default="", max_length=128)


class CustomOperationOut(CustomOperationIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str
    instance_types: list[str]
    parameters: list[ParameterDef]


class RunIn(BaseModel):
    # Values of the parameters by name, e.g. {"KRNLREL": "793", "ONLYPREPARE": true}.
    parameters: dict[str, str | int | bool] = {}


class MassOperationIn(BaseModel):
    operation: str
    target_type: Literal["SYSTEM", "INSTANCE", "HOST"]
    target_ids: list[int] = Field(min_length=1, max_length=500)
    parallel: int = Field(default=5, ge=1, le=20)
    stop_on_error: bool = False
    # For custom operations: parameter values by name.
    parameters: dict[str, str | int | bool] = {}


class SystemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=1000)
    # May be empty: a system of services and containers only, or filled later.
    instance_ids: list[int] = Field(default=[], max_length=200)
    pool_id: int | None = None
    # Unassigned databases that are no instances, e.g. the MaxDB of a content server.
    database_ids: list[int] = Field(default=[], max_length=200)
    # Services and containers defined with the system (system_id is ignored).
    custom_instances: list[CustomInstanceIn] = Field(default=[], max_length=50)


Stage = Literal["sandbox", "development", "quality", "preprod", "production"]


class SystemUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=1000)
    # Left out: unchanged; null: no stage.
    stage: Stage | None = None


class InstanceIds(BaseModel):
    instance_ids: list[int] = Field(min_length=1, max_length=200)


class TagsIn(BaseModel):
    # E.g. ["dev", "sla=1"]; replaces all tags.
    tags: list[str] = Field(max_length=50)


class RefreshOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    system: SystemOut
    warnings: list[str]


class DependenciesIn(BaseModel):
    depends_on: list[int] = Field(max_length=100)


class PoolCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=1000)


class PoolUpdate(BaseModel):
    """Omitted fields stay; an empty description removes it."""

    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=1000)


class PoolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    system_ids: list[int]
    host_ids: list[int] = []


class PoolAssignment(BaseModel):
    pool_id: int | None


class StageIn(BaseModel):
    stage: Stage | None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    display_name: str | None
    role: str
    active: bool
    must_change_password: bool
    created_at: datetime
    last_login_at: datetime | None
    # Number of security keys (second factor).
    key_count: int = 0


class SecurityKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    # Host name of OSLO for which the key was registered.
    rp_id: str
    created_at: datetime
    last_used_at: datetime | None


class SecondFactorOut(BaseModel):
    keys: list[SecurityKeyOut]
    recovery_codes_left: int
    # Whether the policy demands a second factor of this user.
    required: bool
    # Host name in the address bar, and why keys cannot be used there ("ip", "insecure").
    host: str
    problem: str | None


class KeyChallengeOut(BaseModel):
    """What the browser passes to navigator.credentials; binary values are base64url."""

    id: str
    options: dict[str, Any]


class ConfirmationIn(BaseModel):
    """Password and, for users with a security key, the answer of a key to a challenge from
    /me/second-factor/challenge or a recovery code."""

    password: str | None = Field(default=None, max_length=1024)
    challenge_id: str | None = Field(default=None, max_length=64)
    credential: dict[str, Any] | None = None
    recovery_code: str | None = Field(default=None, max_length=64)


class SecurityKeyCreate(BaseModel):
    # Id from /me/security-keys/options, which already checked the password.
    challenge_id: str = Field(max_length=64)
    name: str = Field(min_length=1, max_length=64)
    credential: dict[str, Any]


class NewSecurityKeyOut(BaseModel):
    key: SecurityKeyOut
    # Only with the first key, and only in this response.
    recovery_codes: list[str] | None


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]


class SecondFactorPolicyIn(BaseModel):
    policy: Literal["optional", "admins", "all"]


class SecondFactorPolicyOut(SecondFactorPolicyIn):
    # Whether this session was signed in with a security key, needed to make it stricter.
    signed_in_with_key: bool


Role = Literal["viewer", "operator", "configurator", "admin"]


class UserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    display_name: str | None = Field(default=None, max_length=255)
    role: Role
    # Start password; the user must change it at the first sign-in.
    password: str = Field(min_length=1)


class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=255)
    role: Role | None = None
    active: bool | None = None


class PasswordReset(BaseModel):
    password: str = Field(min_length=1)


class TokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    expires_at: datetime | None = None
    # Needed if the user has a security key; the password is not asked for.
    confirmation: ConfirmationIn | None = None


class TokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    prefix: str
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None


class NewTokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # Shown only once; only a hash is stored.
    token: str
    info: TokenOut


class TemplateStepIn(BaseModel):
    # Number of the step; predecessors refer to it. Default: its place in the list.
    position: int | None = Field(default=None, ge=1, le=999)
    # Key of a built-in or custom operation.
    operation: str
    target_type: Literal["INSTANCE", "SYSTEM", "HOST"]
    # Fixed targets; empty: the selection chosen when the template starts.
    targets: list[int] = Field(default=[], max_length=100)
    # Positions of the steps that must have finished first; empty: from the start.
    after: list[int] = Field(default=[], max_length=50)
    # Values of the custom operation's parameters.
    parameters: dict[str, str] = {}
    # Parameters asked for when the template starts (the value above as default).
    ask: list[str] = []
    on_error: Literal["stop", "continue", "stop_and_start"] = "stop"


class TemplateIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    name: str = Field(min_length=1, max_length=128)
    description: str | None = None
    role: Literal["viewer", "operator", "configurator", "admin"] = "operator"
    steps: list[TemplateStepIn] = Field(min_length=1, max_length=50)
    category: str = Field(default="", max_length=128)


class StepTargetOut(BaseModel):
    id: int
    # Name of the target; null if it no longer exists.
    label: str | None


class TemplateStepOut(TemplateStepIn):
    position: int
    # Name of the operation (custom) or its key (built-in); null if it no longer exists.
    name: str | None
    target_labels: list[StepTargetOut] = []


class TemplateOut(BaseModel):
    id: int
    key: str
    name: str
    description: str | None
    # Type of the selection ("$selection") the steps without fixed targets run on; null if
    # every step has fixed targets.
    selection: str | None
    role: str
    category: str = ""
    steps: list[TemplateStepOut]
    # False if a step uses an operation that no longer exists; the template is then not
    # offered for running.
    valid: bool


class TemplateRunIn(RunIn):
    # The selection; empty for a template with fixed targets only.
    target_ids: list[int] = Field(default=[], max_length=500)


class ScheduleIn(BaseModel):
    # Shown in the list; empty: the name of the operation.
    name: str | None = Field(default=None, max_length=128)
    operation: str
    # "" and no targets for a template with fixed targets only.
    target_type: Literal["SYSTEM", "INSTANCE", "HOST", ""]
    target_ids: list[int] = Field(default=[], max_length=500)
    parameters: dict[str, str | int | bool] = {}
    recurrence: Literal["once", "daily", "interval"]
    # once: the moment (with time zone); daily: time_of_day local time and weekdays
    # (1 = Monday, e.g. "12345"); interval: every interval_minutes (at least 5).
    run_at: datetime | None = None
    time_of_day: str | None = None
    weekdays: str = "1234567"
    interval_minutes: int | None = None
    enabled: bool = True


class ScheduleOut(ScheduleIn):
    id: int
    created_by: str
    created_at: datetime
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_activity_id: int | None
    # Status of the last run's activity (SUCCEEDED, FAILED, …), if it still exists.
    last_status: str | None = None
    last_error: str | None


class BuildingBlocksOut(BaseModel):
    # Keys of the operations used most often in the last 90 days, by all users.
    top: list[str]
    # Keys the user marked as favorites.
    favorites: list[str]
    # Every operation a step may use, as in /api/landscape (also those only for templates).
    operations: list[dict] = []


class FavoritesIn(BaseModel):
    operations: list[str] = Field(default=[], max_length=100)


class ExportIn(BaseModel):
    parts: list[str] = Field(min_length=1)
    # With a password the passwords of hosts and SIDs are exported, encrypted with it.
    password: str | None = Field(default=None, min_length=8, max_length=256)


class ImportIn(BaseModel):
    data: dict
    mode: Literal["add", "update"] = "add"
    password: str | None = Field(default=None, max_length=256)
    # False: a preview; nothing is kept.
    apply: bool = False


class ImportReportOut(BaseModel):
    applied: bool
    counts: dict[str, int]
    items: list[dict[str, str]]


class PreferencesIn(BaseModel):
    """Display preferences; omitted ones stay. language "" follows the browser."""

    language: Literal["", "en", "de"] | None = None
    theme: Literal["system", "light", "dark"] | None = None
    # Zone times are shown in; stored and sent are they always in UTC.
    time: Literal["browser", "utc"] | None = None


class PreferencesOut(BaseModel):
    language: str
    theme: str
    time: str


class AttentionRulesIn(BaseModel):
    # Rule -> settings; see attention.DEFAULT_RULES. Missing rules and settings: defaults.
    rules: dict[str, dict]


class AttentionExceptionsIn(BaseModel):
    disabled_rules: list[str] = Field(default=[], max_length=20)
    hidden_systems: list[int] = Field(default=[], max_length=1000)
    hidden_pools: list[int] = Field(default=[], max_length=1000)
