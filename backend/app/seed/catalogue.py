"""Static reference data for the simulated network. All facilities and suppliers are fictional."""

from __future__ import annotations

from dataclasses import dataclass

from app.models.enums import EntityType, FacilityType, Jurisdiction, StorageRequirement

R, C, F = StorageRequirement.ROOM_TEMPERATURE, StorageRequirement.COOL_DRY, StorageRequirement.REFRIGERATED


@dataclass(frozen=True)
class MedicineSeed:
    code: str
    generic_name: str
    strength: str
    dosage_form: str
    unit: str
    storage: StorageRequirement
    therapeutic_class: str
    unit_cost: float
    base_demand: float  # units/day at a reference district hospital
    supplier: str
    hospital_only: bool = False
    seasonal: bool = False
    maternal: bool = False


MEDICINES: list[MedicineSeed] = [
    MedicineSeed("MED-001", "Amoxicillin", "500 mg", "Capsule", "strip (10)", R, "Antibacterial", 0.45, 30, "SUP-06", seasonal=True),
    MedicineSeed("MED-002", "Amoxicillin + Clavulanic acid", "625 mg", "Tablet", "strip (10)", R, "Antibacterial", 1.80, 14, "SUP-06"),
    MedicineSeed("MED-003", "Ceftriaxone", "1 g", "Powder for injection", "vial", R, "Antibacterial", 1.10, 10, "SUP-01"),
    MedicineSeed("MED-004", "Gentamicin", "80 mg/2 mL", "Injection", "ampoule", R, "Antibacterial", 0.35, 12, "SUP-01"),
    MedicineSeed("MED-005", "Metronidazole", "400 mg", "Tablet", "strip (10)", R, "Antibacterial", 0.30, 18, "SUP-06"),
    MedicineSeed("MED-006", "Ciprofloxacin", "500 mg", "Tablet", "strip (10)", R, "Antibacterial", 0.55, 12, "SUP-06"),
    MedicineSeed("MED-007", "Azithromycin", "500 mg", "Tablet", "strip (3)", R, "Antibacterial", 1.60, 6, "SUP-03"),
    MedicineSeed("MED-008", "Doxycycline", "100 mg", "Capsule", "strip (10)", R, "Antibacterial", 0.40, 8, "SUP-06"),
    MedicineSeed("MED-009", "Sulfamethoxazole + Trimethoprim", "800 mg/160 mg", "Tablet", "strip (10)", R, "Antibacterial", 0.35, 16, "SUP-10"),
    MedicineSeed("MED-010", "Benzylpenicillin", "5 MU", "Powder for injection", "vial", R, "Antibacterial", 0.90, 6, "SUP-01"),
    MedicineSeed("MED-011", "Paracetamol", "500 mg", "Tablet", "strip (10)", R, "Analgesic", 0.12, 60, "SUP-07"),
    MedicineSeed("MED-012", "Ibuprofen", "400 mg", "Tablet", "strip (10)", R, "Analgesic", 0.20, 25, "SUP-07"),
    MedicineSeed("MED-013", "Diclofenac", "75 mg/3 mL", "Injection", "ampoule", R, "Analgesic", 0.30, 10, "SUP-03"),
    MedicineSeed("MED-014", "Morphine", "10 mg/mL", "Injection", "ampoule", R, "Opioid analgesic", 1.20, 4, "SUP-01", hospital_only=True),
    MedicineSeed("MED-015", "Tramadol", "50 mg", "Capsule", "strip (10)", R, "Opioid analgesic", 0.40, 8, "SUP-03"),
    MedicineSeed("MED-016", "Metformin", "500 mg", "Tablet", "strip (10)", R, "Antidiabetic", 0.18, 40, "SUP-10"),
    MedicineSeed("MED-017", "Glibenclamide", "5 mg", "Tablet", "strip (10)", R, "Antidiabetic", 0.10, 12, "SUP-10"),
    MedicineSeed("MED-018", "Insulin, soluble (human)", "100 IU/mL", "Injection", "vial (10 mL)", F, "Antidiabetic", 4.50, 5, "SUP-05"),
    MedicineSeed("MED-019", "Insulin, isophane (human)", "100 IU/mL", "Injection", "vial (10 mL)", F, "Antidiabetic", 4.50, 6, "SUP-05"),
    MedicineSeed("MED-020", "Amlodipine", "5 mg", "Tablet", "strip (10)", R, "Cardiovascular", 0.12, 35, "SUP-02"),
    MedicineSeed("MED-021", "Enalapril", "10 mg", "Tablet", "strip (10)", R, "Cardiovascular", 0.15, 20, "SUP-02"),
    MedicineSeed("MED-022", "Hydrochlorothiazide", "25 mg", "Tablet", "strip (10)", R, "Cardiovascular", 0.08, 18, "SUP-02"),
    MedicineSeed("MED-023", "Atenolol", "50 mg", "Tablet", "strip (10)", R, "Cardiovascular", 0.10, 12, "SUP-02"),
    MedicineSeed("MED-024", "Furosemide", "40 mg", "Tablet", "strip (10)", R, "Cardiovascular", 0.10, 10, "SUP-02"),
    MedicineSeed("MED-025", "Furosemide", "10 mg/mL (2 mL)", "Injection", "ampoule", R, "Cardiovascular", 0.25, 8, "SUP-03"),
    MedicineSeed("MED-026", "Atorvastatin", "20 mg", "Tablet", "strip (10)", R, "Cardiovascular", 0.30, 16, "SUP-02"),
    MedicineSeed("MED-027", "Acetylsalicylic acid", "75 mg", "Tablet", "strip (10)", R, "Cardiovascular", 0.06, 20, "SUP-07"),
    MedicineSeed("MED-028", "Oxytocin", "10 IU/mL", "Injection", "ampoule", F, "Maternal health", 0.40, 9, "SUP-05", maternal=True),
    MedicineSeed("MED-029", "Misoprostol", "200 mcg", "Tablet", "tablet", R, "Maternal health", 0.25, 6, "SUP-03", maternal=True),
    MedicineSeed("MED-030", "Magnesium sulfate", "50% (5 g/10 mL)", "Injection", "ampoule", R, "Maternal health", 0.60, 4, "SUP-01", maternal=True),
    MedicineSeed("MED-031", "Ferrous sulfate + Folic acid", "200 mg/0.4 mg", "Tablet", "strip (10)", R, "Maternal health", 0.05, 30, "SUP-10", maternal=True),
    MedicineSeed("MED-032", "Oral rehydration salts", "20.5 g/L", "Powder for oral solution", "sachet", R, "Child health", 0.12, 25, "SUP-08", seasonal=True),
    MedicineSeed("MED-033", "Zinc sulfate", "20 mg", "Dispersible tablet", "strip (10)", R, "Child health", 0.10, 10, "SUP-08", seasonal=True),
    MedicineSeed("MED-034", "Artemether + Lumefantrine", "20 mg/120 mg", "Tablet", "pack (24)", R, "Antimalarial", 1.40, 12, "SUP-04", seasonal=True),
    MedicineSeed("MED-035", "Artesunate", "60 mg", "Powder for injection", "vial", R, "Antimalarial", 2.80, 4, "SUP-04", seasonal=True),
    MedicineSeed("MED-036", "Salbutamol", "100 mcg/dose", "Inhaler", "inhaler", R, "Respiratory", 2.10, 5, "SUP-03"),
    MedicineSeed("MED-037", "Prednisolone", "5 mg", "Tablet", "strip (10)", R, "Corticosteroid", 0.08, 10, "SUP-07"),
    MedicineSeed("MED-038", "Hydrocortisone", "100 mg", "Powder for injection", "vial", R, "Corticosteroid", 1.30, 4, "SUP-01", hospital_only=True),
    MedicineSeed("MED-039", "Omeprazole", "20 mg", "Capsule", "strip (10)", R, "Gastrointestinal", 0.20, 22, "SUP-07"),
    MedicineSeed("MED-040", "Ondansetron", "4 mg/2 mL", "Injection", "ampoule", R, "Gastrointestinal", 0.45, 8, "SUP-03"),
    MedicineSeed("MED-041", "Sodium chloride", "0.9% (500 mL)", "Infusion", "bag", R, "Fluids", 0.80, 30, "SUP-09"),
    MedicineSeed("MED-042", "Compound sodium lactate", "500 mL", "Infusion", "bag", R, "Fluids", 0.85, 22, "SUP-09"),
    MedicineSeed("MED-043", "Glucose", "5% (500 mL)", "Infusion", "bag", R, "Fluids", 0.75, 14, "SUP-09"),
    MedicineSeed("MED-044", "Lidocaine", "2% (20 mL)", "Injection", "vial", R, "Anaesthetic", 0.70, 6, "SUP-03"),
    MedicineSeed("MED-045", "Ketamine", "50 mg/mL (10 mL)", "Injection", "vial", R, "Anaesthetic", 3.20, 2, "SUP-01", hospital_only=True),
    MedicineSeed("MED-046", "Diazepam", "5 mg/mL (2 mL)", "Injection", "ampoule", R, "Anticonvulsant", 0.35, 4, "SUP-03"),
    MedicineSeed("MED-047", "Phenobarbital", "30 mg", "Tablet", "strip (10)", R, "Anticonvulsant", 0.10, 6, "SUP-10"),
    MedicineSeed("MED-048", "Carbamazepine", "200 mg", "Tablet", "strip (10)", R, "Anticonvulsant", 0.25, 8, "SUP-10"),
    MedicineSeed("MED-049", "Tetanus-diphtheria (Td) vaccine", "10-dose", "Injection", "vial", F, "Vaccine", 3.60, 3, "SUP-05"),
    MedicineSeed("MED-050", "Heparin sodium", "5,000 IU/mL (5 mL)", "Injection", "vial", C, "Anticoagulant", 2.40, 4, "SUP-01", hospital_only=True),
]


@dataclass(frozen=True)
class FacilitySeed:
    code: str
    name: str
    type: FacilityType
    region: str
    address: str
    latitude: float
    longitude: float
    has_cold_chain: bool
    scale: float
    profile: str  # SHORTAGE_PRONE | OVERSUPPLY | NORMAL | MATERNITY | OUTBREAK | SUPPLIER_DELAY | DATA_GAPS | REMOTE
    entity: str = "COUNTY-HEALTH"  # key into LEGAL_ENTITIES: who legally owns the facility's stock


@dataclass(frozen=True)
class LegalEntitySeed:
    key: str
    name: str
    entity_type: EntityType
    jurisdiction: Jurisdiction
    gstin: str | None
    tax_id: str | None = None


# Ownership of the simulated network. Registration numbers are obviously fictional placeholders.
# FAC-01..FAC-03 (the A/B/C scenario) and every other facility but one belong to the county network, so
# routine rebalancing works across them exactly as before. Lakeside Mission Hospital (FAC-04) is
# independently owned: it is "Facility D", the cross-entity case that the compliance layer must block.
LEGAL_ENTITIES: list[LegalEntitySeed] = [
    LegalEntitySeed("COUNTY-HEALTH", "County Health Network (Simulated)", EntityType.GOVT_NETWORK, Jurisdiction.IN, "SIM-GSTIN-0001"),
    LegalEntitySeed("LAKESIDE-TRUST", "Lakeside Mission Hospital Trust (Simulated)", EntityType.INDEPENDENT, Jurisdiction.IN, "SIM-GSTIN-0002"),
]
LEGAL_ENTITY_KEYS = {entity.key for entity in LEGAL_ENTITIES}


FACILITIES: list[FacilitySeed] = [
    FacilitySeed("FAC-01", "Harbourview General Hospital", FacilityType.REFERRAL_HOSPITAL, "Central", "1 Harbour Road (simulated)", -1.000, 36.800, True, 2.4, "SHORTAGE_PRONE"),
    FacilitySeed("FAC-02", "Northfield District Hospital", FacilityType.DISTRICT_HOSPITAL, "North", "14 Mill Lane (simulated)", -0.560, 36.880, True, 1.0, "OVERSUPPLY"),
    FacilitySeed("FAC-03", "Eastbrook County Hospital", FacilityType.DISTRICT_HOSPITAL, "East", "3 Brook Street (simulated)", -1.050, 37.300, True, 1.3, "NORMAL"),
    FacilitySeed("FAC-04", "Lakeside Mission Hospital", FacilityType.DISTRICT_HOSPITAL, "South-West", "Lakeshore Drive (simulated)", -1.450, 36.620, True, 1.1, "NORMAL", entity="LAKESIDE-TRUST"),
    FacilitySeed("FAC-05", "Hillcrest Maternity Hospital", FacilityType.SPECIALIST_HOSPITAL, "Central", "22 Crest Avenue (simulated)", -0.880, 36.700, True, 0.8, "MATERNITY"),
    FacilitySeed("FAC-06", "Westgate Health Centre", FacilityType.HEALTH_CENTRE, "West", "Gate Road (simulated)", -1.120, 36.420, True, 0.45, "NORMAL"),
    FacilitySeed("FAC-07", "Southbank Community Clinic", FacilityType.CLINIC, "South", "Riverside Way (simulated)", -1.380, 36.980, False, 0.35, "OUTBREAK"),
    FacilitySeed("FAC-08", "Riverbend Sub-County Hospital", FacilityType.DISTRICT_HOSPITAL, "North-East", "Bend Road (simulated)", -0.720, 37.250, True, 0.8, "SUPPLIER_DELAY"),
    FacilitySeed("FAC-09", "Kingsway Health Centre", FacilityType.HEALTH_CENTRE, "East", "Kingsway (simulated)", -1.250, 37.150, False, 0.4, "DATA_GAPS"),
    FacilitySeed("FAC-10", "Valley Rural Clinic", FacilityType.CLINIC, "Far South", "Valley Track (simulated)", -3.600, 37.600, True, 0.25, "REMOTE"),
]


@dataclass(frozen=True)
class SupplierSeed:
    code: str
    name: str
    lead_time_days: int
    variability_days: int
    on_time_rate: float


SUPPLIERS: list[SupplierSeed] = [
    SupplierSeed("SUP-01", "Central Medical Stores (Simulated)", 14, 3, 0.85),
    SupplierSeed("SUP-02", "Meridian Cardio Generics (Simulated)", 7, 2, 0.92),
    SupplierSeed("SUP-03", "Apex Hospital Supplies (Simulated)", 10, 2, 0.90),
    SupplierSeed("SUP-04", "Northline Medical Logistics (Simulated)", 21, 6, 0.68),
    SupplierSeed("SUP-05", "Coldstream Biologicals (Simulated)", 12, 3, 0.88),
    SupplierSeed("SUP-06", "Unity Anti-Infectives (Simulated)", 9, 2, 0.90),
    SupplierSeed("SUP-07", "Harbor Pharmaceutical Wholesale (Simulated)", 6, 1, 0.95),
    SupplierSeed("SUP-08", "Savanna Paediatric Supply (Simulated)", 18, 4, 0.75),
    SupplierSeed("SUP-09", "Crestline Infusion Products (Simulated)", 8, 2, 0.90),
    SupplierSeed("SUP-10", "Keystone Essential Medicines (Simulated)", 15, 3, 0.80),
]

DEMO_PASSWORD = "MedFlux-Demo-2026"


@dataclass(frozen=True)
class UserSeed:
    name: str
    email: str
    role: str
    facility_code: str | None


USERS: list[UserSeed] = [
    UserSeed("Network Administrator", "admin@medflux.demo", "ADMIN", None),
    UserSeed("Amara Okafor", "inventory.harbourview@medflux.demo", "INVENTORY_MANAGER", "FAC-01"),
    UserSeed("Daniel Mwangi", "inventory.northfield@medflux.demo", "INVENTORY_MANAGER", "FAC-02"),
    UserSeed("Priya Raman", "pharmacy@medflux.demo", "PHARMACY_ADMIN", None),
    UserSeed("Tomás Silva", "coordinator@medflux.demo", "SUPPLY_COORDINATOR", None),
    UserSeed("Grace Achieng", "procurement@medflux.demo", "PROCUREMENT_OFFICER", None),
]
