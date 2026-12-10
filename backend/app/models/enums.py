"""Domain enumerations shared by models, schemas and engines."""

from enum import StrEnum


class RoleCode(StrEnum):
    ADMIN = "ADMIN"
    INVENTORY_MANAGER = "INVENTORY_MANAGER"
    PHARMACY_ADMIN = "PHARMACY_ADMIN"
    SUPPLY_COORDINATOR = "SUPPLY_COORDINATOR"
    PROCUREMENT_OFFICER = "PROCUREMENT_OFFICER"


class FacilityType(StrEnum):
    REFERRAL_HOSPITAL = "REFERRAL_HOSPITAL"
    DISTRICT_HOSPITAL = "DISTRICT_HOSPITAL"
    SPECIALIST_HOSPITAL = "SPECIALIST_HOSPITAL"
    HEALTH_CENTRE = "HEALTH_CENTRE"
    CLINIC = "CLINIC"


class EntityType(StrEnum):
    """Kind of legal owner of a facility's stock (who holds the licence, who is invoiced)."""

    GOVT_NETWORK = "GOVT_NETWORK"
    PRIVATE_GROUP = "PRIVATE_GROUP"
    INDEPENDENT = "INDEPENDENT"


class Jurisdiction(StrEnum):
    IN = "IN"
    US = "US"


class LegalityMode(StrEnum):
    """How stock may move between two facilities, decided by who owns them (compliance layer)."""

    SAME_ENTITY = "SAME_ENTITY"  # one legal entity: routine rebalancing is permitted
    CROSS_ENTITY_PATIENT = "CROSS_ENTITY_PATIENT"  # different entities: only for an open patient-specific request
    CROSS_ENTITY_BLOCKED = "CROSS_ENTITY_BLOCKED"  # different entities, no patient request: nothing may move


class StorageRequirement(StrEnum):
    ROOM_TEMPERATURE = "ROOM_TEMPERATURE"
    COOL_DRY = "COOL_DRY"
    REFRIGERATED = "REFRIGERATED"


class MovementType(StrEnum):
    OPENING_BALANCE = "OPENING_BALANCE"
    RECEIPT = "RECEIPT"
    CONSUMPTION = "CONSUMPTION"
    TRANSFER_OUT = "TRANSFER_OUT"
    TRANSFER_IN = "TRANSFER_IN"
    ADJUSTMENT = "ADJUSTMENT"
    EXPIRY_WRITE_OFF = "EXPIRY_WRITE_OFF"


class ReservationKind(StrEnum):
    CLINICAL_ALLOCATION = "CLINICAL_ALLOCATION"
    TRANSFER_COMMITMENT = "TRANSFER_COMMITMENT"


class ReservationStatus(StrEnum):
    ACTIVE = "ACTIVE"
    RELEASED = "RELEASED"
    FULFILLED = "FULFILLED"


class PurchaseOrderStatus(StrEnum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    CONFIRMED = "CONFIRMED"
    RECEIVED = "RECEIVED"
    CANCELLED = "CANCELLED"


OPEN_PO_STATUSES = (PurchaseOrderStatus.SUBMITTED, PurchaseOrderStatus.CONFIRMED)


class RiskLevel(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


RISK_ORDER = {RiskLevel.CRITICAL: 0, RiskLevel.HIGH: 1, RiskLevel.MEDIUM: 2, RiskLevel.LOW: 3}


class ExpiryRisk(StrEnum):
    EXPIRED = "EXPIRED"
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    NORMAL = "NORMAL"


class Confidence(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class Priority(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


PRIORITY_ORDER = {Priority.CRITICAL: 0, Priority.HIGH: 1, Priority.MEDIUM: 2, Priority.LOW: 3}


class RecommendationType(StrEnum):
    TRANSFER = "TRANSFER"
    PROCUREMENT = "PROCUREMENT"


class RecommendationStatus(StrEnum):
    OPEN = "OPEN"
    ACCEPTED = "ACCEPTED"
    DISMISSED = "DISMISSED"
    SUPERSEDED = "SUPERSEDED"


class TransferMode(StrEnum):
    SHORTAGE = "SHORTAGE"
    WASTAGE_PREVENTION = "WASTAGE_PREVENTION"


class TransferStatus(StrEnum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class EngineName(StrEnum):
    REDISTRIBUTION = "REDISTRIBUTION"
    PROCUREMENT = "PROCUREMENT"


class BriefGenerator(StrEnum):
    DETERMINISTIC = "DETERMINISTIC"
    LLM = "LLM"


class ConsumptionSource(StrEnum):
    SEED = "SEED"
    MANUAL = "MANUAL"
    IMPORT = "IMPORT"
