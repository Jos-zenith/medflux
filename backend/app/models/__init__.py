"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from app.models.base import Base
from app.models.compliance import LegalEntity
from app.models.identity import AuditLog, IdempotencyRecord, Role, SystemSetting, User
from app.models.inventory import ConsumptionRecord, InventoryBatch, StockMovement, StockReservation
from app.models.intelligence import DecisionBrief, ForecastRun, ForecastSnapshot, Recommendation, RecommendationRun
from app.models.network import Facility, Medicine, StockPolicy, Supplier
from app.models.procurement import PurchaseOrder, PurchaseOrderItem
from app.models.simulation import SimulationScenario
from app.models.transfers import TransferItem, TransferProposal

__all__ = [
    "AuditLog",
    "Base",
    "ConsumptionRecord",
    "DecisionBrief",
    "Facility",
    "ForecastRun",
    "ForecastSnapshot",
    "IdempotencyRecord",
    "InventoryBatch",
    "LegalEntity",
    "Medicine",
    "PurchaseOrder",
    "PurchaseOrderItem",
    "Recommendation",
    "RecommendationRun",
    "Role",
    "SimulationScenario",
    "StockMovement",
    "StockPolicy",
    "StockReservation",
    "Supplier",
    "SystemSetting",
    "TransferItem",
    "TransferProposal",
    "User",
]
