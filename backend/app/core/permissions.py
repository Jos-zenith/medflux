"""Role-based permissions (PRD §9). Effective permissions also depend on governance settings."""

from __future__ import annotations

from app.engine.params import GovernanceParams
from app.models.enums import RoleCode

INVENTORY_READ = "inventory:read"
INVENTORY_WRITE = "inventory:write"
CONSUMPTION_WRITE = "consumption:write"
INTELLIGENCE_RUN = "intelligence:run"
TRANSFER_CREATE = "transfer:create"
TRANSFER_APPROVE = "transfer:approve"
TRANSFER_COMPLETE = "transfer:complete"
PROCUREMENT_RUN = "procurement:run"
PROCUREMENT_ORDER = "procurement:order"
FACILITY_MANAGE = "facility:manage"
CATALOGUE_MANAGE = "catalogue:manage"
USERS_MANAGE = "users:manage"
SETTINGS_MANAGE = "settings:manage"
SIMULATION_RUN = "simulation:run"
SIMULATION_RESET = "simulation:reset"
AUDIT_READ = "audit:read"

ALL_PERMISSIONS = [
    INVENTORY_READ,
    INVENTORY_WRITE,
    CONSUMPTION_WRITE,
    INTELLIGENCE_RUN,
    TRANSFER_CREATE,
    TRANSFER_APPROVE,
    TRANSFER_COMPLETE,
    PROCUREMENT_RUN,
    PROCUREMENT_ORDER,
    FACILITY_MANAGE,
    CATALOGUE_MANAGE,
    USERS_MANAGE,
    SETTINGS_MANAGE,
    SIMULATION_RUN,
    SIMULATION_RESET,
    AUDIT_READ,
]

DEFAULT_ROLES: dict[RoleCode, tuple[str, str, list[str]]] = {
    RoleCode.ADMIN: ("Network administrator", "Oversees facilities, users and supply operations.", ALL_PERMISSIONS),
    RoleCode.INVENTORY_MANAGER: (
        "Hospital inventory manager",
        "Monitors inventory and expiry; proposes, approves (if enabled) and completes transfers.",
        [
            INVENTORY_READ,
            INVENTORY_WRITE,
            CONSUMPTION_WRITE,
            INTELLIGENCE_RUN,
            TRANSFER_CREATE,
            TRANSFER_APPROVE,
            TRANSFER_COMPLETE,
            SIMULATION_RUN,
            AUDIT_READ,
        ],
    ),
    RoleCode.PHARMACY_ADMIN: (
        "Pharmacy administrator",
        "Manages medicine availability and the catalogue.",
        [INVENTORY_READ, INVENTORY_WRITE, CONSUMPTION_WRITE, INTELLIGENCE_RUN, TRANSFER_CREATE, CATALOGUE_MANAGE, SIMULATION_RUN, AUDIT_READ],
    ),
    RoleCode.SUPPLY_COORDINATOR: (
        "Supply-chain coordinator",
        "Evaluates inter-facility transfers and records completed movements.",
        [INVENTORY_READ, INTELLIGENCE_RUN, TRANSFER_CREATE, TRANSFER_COMPLETE, SIMULATION_RUN, AUDIT_READ],
    ),
    RoleCode.PROCUREMENT_OFFICER: (
        "Procurement officer",
        "Plans medicine purchases and manages purchase orders.",
        [INVENTORY_READ, INTELLIGENCE_RUN, PROCUREMENT_RUN, PROCUREMENT_ORDER, SIMULATION_RUN, AUDIT_READ],
    ),
}


def effective_permissions(role_code: RoleCode, role_permissions: list[str], governance: GovernanceParams) -> set[str]:
    permissions = set(role_permissions)
    if role_code == RoleCode.INVENTORY_MANAGER and not governance.inventory_manager_can_approve:
        permissions.discard(TRANSFER_APPROVE)
    return permissions
