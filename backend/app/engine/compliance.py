"""Compliance layer: who may move stock to whom.

Pure functions over in-memory facility data; nothing here touches the database, so every rule is
unit-testable and the same verdict is reached whether a transfer is recommended, proposed, approved or
simulated.

Rules (PRD §Compliance broker layer, B1):

* ``SAME_ENTITY``            same legal entity            → routine rebalancing is permitted.
* ``CROSS_ENTITY_PATIENT``   different entities, and an open patient-specific request for the receiving
                             facility exists              → only that patient's quantity may move.
* ``CROSS_ENTITY_BLOCKED``   different entities, no request → nothing may move.

A facility whose legal entity is not recorded cannot be verified, so it is treated as blocked
(fail closed): an unknown owner must never be mistaken for the same owner.

``CROSS_ENTITY_PATIENT`` is recognised here, but the engine does not yet let a patient request authorise a
transfer (``permits_transfer`` is true only for ``SAME_ENTITY``): there is no request or dual-approval
workflow behind it yet, so no request can exist and every cross-entity pair stays blocked.

These rules encode an engineering reading of the domain, not legal advice. Real deployments need the rules
reviewed by a pharmacy-law adviser for their jurisdiction.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.models.enums import LegalityMode

if TYPE_CHECKING:
    from app.engine.network import FacilityNode

REASON_BLOCKED = "Different legal entity: routine rebalancing not permitted"
REASON_UNVERIFIED = "Legal entity not recorded: ownership cannot be verified, so no transfer is permitted"
REASON_SAME = "Same legal entity: routine rebalancing allowed"
REASON_PATIENT = "Different legal entity: only the quantity for an open patient-specific request may move"


@dataclass(frozen=True)
class PatientNeed:
    """An open patient-specific request. It carries a token, never a patient's identity."""

    request_id: int
    facility_id: int  # the facility treating the patient, i.e. the recipient
    medicine_id: int
    quantity: int


@dataclass(frozen=True)
class LegalityVerdict:
    mode: LegalityMode
    reason: str
    detail: str
    donor_entity: str | None
    recipient_entity: str | None
    patient_request_id: int | None = None
    quantity_cap: int | None = None

    @property
    def permits_transfer(self) -> bool:
        return self.mode is LegalityMode.SAME_ENTITY

    def to_dict(self) -> dict:
        return {
            "mode": self.mode.value,
            "permits_transfer": self.permits_transfer,
            "reason": self.reason,
            "detail": self.detail,
            "donor_entity": self.donor_entity,
            "recipient_entity": self.recipient_entity,
            "patient_request_id": self.patient_request_id,
            "quantity_cap": self.quantity_cap,
        }


def _licence(facility: FacilityNode) -> str:
    return facility.drug_licence_no or "licence not recorded"


def _entity(facility: FacilityNode) -> str:
    return facility.legal_entity_name or f"entity #{facility.legal_entity_id}"


def assess_legality(
    donor: FacilityNode,
    recipient: FacilityNode,
    open_requests: Sequence[PatientNeed] = (),
    *,
    medicine_id: int | None = None,
) -> LegalityVerdict:
    """Classify a donor → recipient pair and explain the verdict."""
    donor_entity = donor.legal_entity_name
    recipient_entity = recipient.legal_entity_name

    if donor.legal_entity_id is None or recipient.legal_entity_id is None:
        missing = [f.name for f in (donor, recipient) if f.legal_entity_id is None]
        return LegalityVerdict(
            LegalityMode.CROSS_ENTITY_BLOCKED,
            REASON_UNVERIFIED,
            f"No legal entity is recorded for {' and '.join(missing)}. Record the owner of each facility before "
            "stock can move between them.",
            donor_entity,
            recipient_entity,
        )

    if donor.legal_entity_id == recipient.legal_entity_id:
        return LegalityVerdict(
            LegalityMode.SAME_ENTITY,
            REASON_SAME,
            f"{donor.name} and {recipient.name} are both owned by {_entity(donor)}. "
            f"Drug licences: {donor.code} {_licence(donor)}; {recipient.code} {_licence(recipient)}.",
            donor_entity,
            recipient_entity,
        )

    matching = sorted(
        (r for r in open_requests if r.facility_id == recipient.id and (medicine_id is None or r.medicine_id == medicine_id)),
        key=lambda r: r.request_id,
    )
    if matching:
        request = matching[0]
        return LegalityVerdict(
            LegalityMode.CROSS_ENTITY_PATIENT,
            REASON_PATIENT,
            f"{donor.name} ({_entity(donor)}) and {recipient.name} ({_entity(recipient)}) are different legal "
            f"entities. Open patient-specific request #{request.request_id} allows at most {request.quantity} "
            "unit(s), with pharmacist approval on both sides.",
            donor_entity,
            recipient_entity,
            patient_request_id=request.request_id,
            quantity_cap=request.quantity,
        )

    return LegalityVerdict(
        LegalityMode.CROSS_ENTITY_BLOCKED,
        REASON_BLOCKED,
        f"{donor.name} is owned by {_entity(donor)} and {recipient.name} by {_entity(recipient)}. Stock may "
        "cross legal entities only to fill a patient-specific request. For network replenishment use "
        "procurement, or return the surplus to the supplier.",
        donor_entity,
        recipient_entity,
    )


def legality_mode(
    donor: FacilityNode,
    recipient: FacilityNode,
    open_requests: Sequence[PatientNeed] = (),
    *,
    medicine_id: int | None = None,
) -> LegalityMode:
    """The legality mode of a donor → recipient pair (see :func:`assess_legality` for the explanation)."""
    return assess_legality(donor, recipient, open_requests, medicine_id=medicine_id).mode
