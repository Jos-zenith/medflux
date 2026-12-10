/** Types mirror the FastAPI responses (verified against live responses from the running API). */

export type RiskLevel = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW';
export type ExpiryStatus = 'EXPIRED' | 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'NORMAL';
export type ConfidenceLevel = 'HIGH' | 'MEDIUM' | 'LOW';
export type Priority = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW';
export type TransferStatus = 'PENDING_APPROVAL' | 'APPROVED' | 'REJECTED' | 'COMPLETED' | 'CANCELLED';
export type OrderStatus = 'DRAFT' | 'SUBMITTED' | 'CONFIRMED' | 'RECEIVED' | 'CANCELLED';
export type RecommendationType = 'TRANSFER' | 'PROCUREMENT';
/** Who may move stock between two facilities, decided by who owns each (compliance layer). */
export type LegalityMode = 'SAME_ENTITY' | 'CROSS_ENTITY_PATIENT' | 'CROSS_ENTITY_BLOCKED';
export type RecommendationStatus = 'OPEN' | 'ACCEPTED' | 'DISMISSED' | 'SUPERSEDED' | 'EXPIRED';
export type MovementType =
	| 'OPENING_BALANCE'
	| 'RECEIPT'
	| 'CONSUMPTION'
	| 'TRANSFER_OUT'
	| 'TRANSFER_IN'
	| 'ADJUSTMENT'
	| 'EXPIRY_WRITE_OFF';

export const RISK_LEVELS: RiskLevel[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'];

export interface Page<T> {
	items: T[];
	total: number;
	limit: number;
	offset: number;
}

export interface Ref {
	id: number;
	name: string;
}

export interface MedicineRef extends Ref {
	unit: string;
}

export type RiskCounts = Record<RiskLevel, number>;

// --- Identity -------------------------------------------------------------------------------------

export interface User {
	id: number;
	name: string;
	email: string;
	role_code: string;
	role_name: string;
	facility_id: number | null;
	facility_name: string | null;
	is_active: boolean;
	last_login_at: string | null;
	permissions: string[];
}

export interface TokenResponse {
	access_token: string;
	refresh_token: string;
	token_type: string;
	expires_in: number;
	user: User;
}

export interface Role {
	id: number;
	code: string;
	name: string;
	description: string;
	permissions: string[];
}

export interface AuditEntry {
	id: number;
	user_id: number | null;
	user_name: string | null;
	action: string;
	entity_type: string;
	entity_id: string | null;
	details: Record<string, unknown>;
	created_at: string;
}

export interface SystemStatus {
	app: string;
	environment: string;
	simulation_date: string;
	seed: number;
	simulated_data: boolean;
	data_notice: string;
	llm_narration: NarrationStatus;
}

export interface NarrationStatus {
	enabled: boolean;
	model: string | null;
	role: string;
}

// --- Network --------------------------------------------------------------------------------------

export interface Facility {
	id: number;
	code: string;
	name: string;
	type: string;
	region: string;
	address: string;
	latitude: number;
	longitude: number;
	has_cold_chain: boolean;
	is_active: boolean;
	legal_entity_id: number | null;
	legal_entity_name: string | null;
	drug_licence_no: string | null;
	district: string | null;
}

export interface LegalEntity {
	id: number;
	name: string;
	entity_type: 'GOVT_NETWORK' | 'PRIVATE_GROUP' | 'INDEPENDENT';
	jurisdiction: 'IN' | 'US';
	gstin: string | null;
	tax_id: string | null;
}

export interface LegalEntityWithFacilities extends LegalEntity {
	facilities: { id: number; code: string; name: string; drug_licence_no: string | null; district: string | null }[];
}

export interface Legality {
	mode: LegalityMode;
	permits_transfer: boolean;
	reason: string;
	detail: string;
	donor_entity: string | null;
	recipient_entity: string | null;
	patient_request_id: number | null;
	quantity_cap: number | null;
}

export interface FacilitySummary extends Facility {
	series: number;
	risk_counts: RiskCounts;
	below_safety_stock: number;
}

export interface Medicine {
	id: number;
	code: string;
	generic_name: string;
	strength: string;
	dosage_form: string;
	display_name: string;
	unit: string;
	storage_requirement: string;
	therapeutic_class: string;
	is_essential: boolean;
	unit_cost: number;
}

export interface Supplier {
	id: number;
	code: string;
	name: string;
	lead_time_days: number;
	lead_time_variability_days: number;
	on_time_rate: number;
}

export interface StockPolicy {
	id: number;
	facility_id: number;
	medicine_id: number;
	safety_stock: number;
	review_period_days: number;
	supplier_id: number | null;
	supplier_name: string | null;
	lead_time_days: number;
}

// --- Stock position & forecasts ------------------------------------------------------------------

export interface SeriesRow {
	snapshot_id: number;
	series_id?: number;
	facility_id: number;
	facility_name: string;
	facility_code: string;
	medicine_id: number;
	medicine_name: string;
	unit: string;
	is_essential: boolean;
	risk_level: RiskLevel;
	days_until_stockout: number | null;
	projected_stockout_date: string | null;
	days_of_cover: number | null;
	forecast_daily_demand: number;
	usable_stock: number;
	physical_stock: number;
	reserved_stock: number;
	safety_stock: number;
	below_safety_stock: boolean;
	method: string;
	confidence: ConfidenceLevel;
	flag_codes: string[];
	recommended_action: string;
}

export interface TrajectoryPoint {
	date: string;
	closing: number;
	unmet: number;
	received: number;
	expired: number;
}

export interface ConfidenceDetail {
	level: ConfidenceLevel;
	score: number;
	factors: { factor: string; impact: number; detail: string }[];
}

export interface DataQuality {
	flags: { code: string; severity: string; message: string }[];
	observed_days: number;
	lookback_days: number;
	missing_days_30: number;
	last_observed_date: string | null;
	volatility_cv: number | null;
	spikes: { date: string; quantity: number; z?: number }[];
}

export interface StockoutCalculation {
	average_daily_consumption: {
		adc_7: number | null;
		adc_14: number | null;
		adc_30: number | null;
		adc_lookback: number | null;
		weighted_ma: number | null;
		weighted_ma_formula: string;
		ewma: number | null;
		ewma_span_days: number;
	};
	forecast: { method: string; daily_demand: number; override: boolean; trend_per_day: number | null; trend_applied: number };
	usable_stock: {
		formula: string;
		physical_non_expired: number;
		expired_excluded: number;
		reserved_clinical: number;
		committed_outbound: number;
		value: number;
	};
	days_of_stock_cover: { formula: string; value: number | null };
	projection: {
		description: string;
		horizon_days: number;
		inbound: { date: string; quantity: number; source: string; reference?: string }[];
		stockout_day_index: number | null;
		stockout_date: string | null;
		cover_days: number | null;
		unmet_demand_30d: number;
		expiry_wastage_30d: number;
	};
	risk_rule: string;
	safety_stock: number;
	lead_time_days: number;
	backtest_wape: number | null;
	confidence: ConfidenceDetail;
	recommended_action: string;
	below_safety_stock: boolean;
	trajectory: TrajectoryPoint[];
}

export interface RiskHistoryPoint {
	run_id: number;
	created_at: string;
	trigger: string;
	risk_level: RiskLevel;
	days_until_stockout: number | null;
	usable_stock: number;
	forecast_daily_demand: number;
	confidence: ConfidenceLevel;
}

export interface StockoutDetail extends SeriesRow {
	run_id: number;
	as_of_date: string;
	data_quality: DataQuality;
	calculation: StockoutCalculation;
	history: RiskHistoryPoint[];
	is_latest?: boolean;
}

export interface SeriesPage extends Page<SeriesRow> {
	forecast_run_id: number;
	as_of: string;
	risk_counts?: RiskCounts;
	thresholds?: Record<string, number>;
}

export interface Batch {
	id: number;
	facility_id: number;
	facility_name: string;
	medicine_id: number;
	medicine_name: string;
	unit: string;
	batch_no: string;
	manufacturing_date: string;
	expiry_date: string;
	days_to_expiry: number;
	expiry_status: ExpiryStatus;
	quantity: number;
	reserved: number;
	usable: number;
	unit_cost: number;
	received_date: string | null;
	storage_location: string;
	source_batch_id: number | null;
	version: number;
}

export interface Movement {
	id: number;
	batch_id: number;
	batch_no: string;
	facility_id: number;
	facility_name: string;
	medicine_id: number;
	medicine_name: string;
	movement_type: MovementType;
	quantity: number;
	balance_after: number;
	business_date: string;
	reference_type: string | null;
	reference_id: string | null;
	reason: string;
	performed_by: number | null;
	performed_by_name: string | null;
	occurred_at: string;
}

export interface Reservation {
	id: number;
	batch_id: number;
	batch_no: string;
	facility_id: number;
	medicine_id: number;
	quantity: number;
	kind: 'CLINICAL_ALLOCATION' | 'TRANSFER_COMMITMENT';
	status: 'ACTIVE' | 'RELEASED' | 'FULFILLED';
	reference_type: string | null;
	reference_id: string | null;
	reason: string;
	created_by: number | null;
	created_at: string;
	resolved_at: string | null;
}

export interface SeriesDetail {
	series_id: number;
	as_of: string;
	snapshot: StockoutDetail;
	policy: { safety_stock: number; review_period_days: number; supplier_id: number | null; supplier_name: string | null; lead_time_days: number };
	batches: Batch[];
	movements: Movement[];
	reservations: Reservation[];
	open_orders: PurchaseOrder[];
	transfers: Proposal[];
	in_transit: Proposal[];
	consumption: { date: string; quantity: number | null }[];
	simulated_data: boolean;
}

export interface ConsumptionTrend {
	facility_id: number;
	medicine_id: number;
	points: { date: string; quantity: number | null }[];
	observed_days: number;
	missing_days: number;
	mean: number | null;
}

// --- Expiry ---------------------------------------------------------------------------------------

export interface ExpiryAssessment {
	batch_id: number;
	batch_no: string;
	facility_id: number;
	medicine_id: number;
	quantity: number;
	reserved_clinical: number;
	committed_transfer: number;
	expiry_date: string;
	manufacturing_date: string;
	days_to_expiry: number;
	status: ExpiryStatus;
	fefo_rank: number;
	daily_demand: number;
	expected_consumption: number;
	potential_surplus: number;
	unit_cost: number;
	value_at_risk: number;
	facility_name?: string;
	medicine_name?: string;
	unit?: string;
	usable?: number;
}

export interface ExpiryBucket {
	batches: number;
	units: number;
	potential_wastage_units: number;
	value_at_risk: number;
}

export interface ExpiryOverview {
	as_of: string;
	forecast_run_id: number;
	total_batches: number;
	near_expiry_batches: number;
	expired_batches: number;
	units_approaching_expiry: number;
	potential_wastage_units: number;
	potential_wastage_value: number;
	expired_value: number;
	by_status: Record<ExpiryStatus, ExpiryBucket>;
	by_facility: { facility_id: number; facility_name: string; batches_at_risk: number; potential_wastage_units: number; value_at_risk: number }[];
	thresholds: { critical_max_days: number; high_max_days: number; medium_max_days: number };
}

export interface ExpiryRecipient {
	facility_id: number;
	facility_name: string;
	feasible: boolean;
	absorbable_quantity: number | null;
	proposed_quantity: number;
	transit_days: number | null;
	transport_cost: number | null;
	wastage_avoided_units: number;
	reasons: string[];
}

export interface ExpiryBatchDetail {
	assessment: ExpiryAssessment;
	facility_name: string;
	medicine_name: string;
	unit: string;
	siblings: ExpiryAssessment[];
	eligible_recipients: ExpiryRecipient[];
	forecast_run_id: number;
	method_note: string;
}

// --- Recommendations, transfers, procurement -----------------------------------------------------

export interface ConstraintCheck {
	code: string;
	label: string;
	passed: boolean;
	detail: string;
	value: number | null;
	limit: number | null;
}

export interface ImpactWindow {
	days_until_stockout: number | null;
	stockout_date: string | null;
	cover_days: number | null;
	risk: RiskLevel;
	unmet_demand_window: number;
	min_stock_window: number;
	closing_stock_window_end: number;
	safety_stock: number;
	window_days: number;
}

export interface TransferCandidate {
	mode: 'SHORTAGE' | 'WASTAGE_PREVENTION';
	medicine_id: number;
	recipient_id: number;
	donor_id: number;
	feasible: boolean;
	quantity: number;
	requested_quantity: number | null;
	components: Record<string, number | string>;
	binding_constraint: string;
	checks: ConstraintCheck[];
	rejection_reasons: string[];
	excluded_batches: string[];
	allocations: { batch_id: number; batch_no: string; expiry_date: string; quantity: number; donor_projected_waste?: number }[];
	transport: {
		straight_line_km: number;
		road_km: number;
		drive_hours: number;
		transit_days: number;
		cost: number;
		cold_chain_required: boolean;
	} | null;
	recipient_impact: {
		before: ImpactWindow;
		after: ImpactWindow;
		daily_demand: number;
		usable_stock: number;
		projected_wastage_before: number;
		projected_wastage_after: number;
	} | null;
	donor_impact: {
		before: ImpactWindow;
		after: ImpactWindow;
		daily_demand: number;
		usable_stock: number;
		usable_stock_after: number;
		projected_wastage_before: number;
		projected_wastage_after: number;
	} | null;
	objective: {
		formula: string;
		weights: Record<string, number>;
		J_do_nothing: number;
		J_transfer: number;
		improvement: number;
		C_transport_cost: number;
		U_unmet_units: { before: number; after: number };
		W_wastage_units: { before: number; after: number };
	} | null;
	unavoidable_shortfall_units: number;
	arrival_date: string | null;
	legality: Legality | null;
	validated_as_of?: string;
	recommended_quantity?: number;
}

export interface AlternativeDonor {
	donor_id: number;
	facility_id: number;
	facility_name: string;
	feasible: boolean;
	quantity: number;
	binding_constraint: string;
	improvement: number | null;
	transit_days: number | null;
	transport_cost: number | null;
	rejection_reasons: string[];
	legality_mode: LegalityMode | null;
}

export interface ProcurementCalculation {
	inventory_position: {
		formula: string;
		on_hand: number;
		confirmed_inbound_po: number;
		approved_inbound_transfers: number;
		reserved_clinical: number;
		committed_outbound: number;
		expiring_unusable: number;
		value: number;
	};
	target_stock: {
		formula: string;
		daily_demand: number;
		lead_time_days: number;
		review_period_days: number;
		forecast_demand: number;
		safety_stock: number;
		value: number;
	};
	reorder_quantity: { formula: string; raw: number; value: number };
	urgency: { days_until_stockout: number | null; rule: string; reason: string };
	open_orders: { reference: string; quantity: number; eta: string; overdue: boolean }[];
	redistribution: {
		offset_units: number;
		reference: { recommendation_ids: number[]; donors: string[] };
		net_order_if_transfer_approved: number;
	} | null;
}

export interface Recommendation {
	id: number;
	run_id: number;
	type: RecommendationType;
	priority: Priority;
	status: RecommendationStatus;
	facility: Ref;
	source_facility: Ref | null;
	medicine: MedicineRef;
	quantity: number;
	score: number | null;
	title: string;
	explanation: string;
	mode: 'SHORTAGE' | 'WASTAGE_PREVENTION' | null;
	created_at: string;
	resolved_at: string | null;
	resolved_by: number | null;
	evidence: RecommendationEvidence | null;
}

export interface RecommendationEvidence {
	mode?: string;
	candidate?: TransferCandidate;
	rank_within_recipient?: number;
	alternatives?: AlternativeDonor[];
	rejected?: AlternativeDonor[];
	calculation?: ProcurementCalculation;
	supplier?: { id: number; name: string; lead_time_days: number } | null;
	estimated_value?: number;
	net_order_if_transfer_approved?: number;
	provenance?: { forecast_run_id: number; recommendation_run_id: number; as_of: string };
	dismissal?: { reason: string; by: number; at: string };
	[key: string]: unknown;
}

export interface RecommendationRun {
	id: number;
	engine: 'REDISTRIBUTION' | 'PROCUREMENT';
	as_of_date: string;
	forecast_run_id: number;
	duration_ms: number;
	created_at: string;
	summary: Record<string, unknown>;
}

export interface Proposal {
	id: number;
	proposal_no: string;
	recommendation_id: number | null;
	source_facility: Ref;
	destination_facility: Ref;
	medicine: MedicineRef;
	mode: 'SHORTAGE' | 'WASTAGE_PREVENTION';
	status: TransferStatus;
	quantity: number;
	legality_mode: LegalityMode | null;
	transit_days: number | null;
	transport_cost: number | null;
	expected_arrival_date: string | null;
	notes: string;
	created_by: number | null;
	created_at: string;
	approved_by: number | null;
	approved_at: string | null;
	rejected_by: number | null;
	rejected_at: string | null;
	rejection_reason: string | null;
	completed_by: number | null;
	completed_at: string | null;
	cancelled_by: number | null;
	cancelled_at: string | null;
	version: number;
	items: { id: number; batch_id: number; batch_no: string; expiry_date: string; quantity: number; destination_batch_id: number | null }[];
	evidence: TransferCandidate | null;
	approval_validation: TransferCandidate | null;
	outcome: {
		recipient: { before: ImpactWindow; after_completion: OutcomeSnapshot };
		donor: { before: ImpactWindow; after_completion: OutcomeSnapshot };
		predicted_after: { recipient: ImpactWindow; donor: ImpactWindow };
		ledger: { batch_id: number; out_movement_id: number; in_movement_id: number; in_batch_id: number; quantity: number }[];
		recalculated_as_of: string;
	} | null;
	/** user id → display name for everyone who acted on the proposal (detail responses only). */
	actors: Record<string, string>;
}

export interface OutcomeSnapshot {
	usable_stock: number;
	physical_stock: number;
	daily_demand: number;
	days_until_stockout: number | null;
	stockout_date: string | null;
	cover_days: number | null;
	risk: RiskLevel;
	safety_stock: number;
	unmet_demand_30d: number;
}

export interface PurchaseOrder {
	id: number;
	po_number: string;
	facility: Ref;
	supplier: Ref | null;
	status: OrderStatus;
	order_date: string;
	expected_date: string | null;
	received_date: string | null;
	overdue: boolean;
	recommendation_id: number | null;
	notes: string;
	created_by: number | null;
	created_at: string;
	version: number;
	total_value: number;
	items: { id: number; medicine_id: number; medicine_name: string; unit: string; quantity: number; received_quantity: number; unit_cost: number }[];
}

// --- Decision briefs -----------------------------------------------------------------------------

/** The transfer a brief is about, as re-verified against current stock when the brief was generated. */
export interface BriefTransfer {
	mode: 'SHORTAGE' | 'WASTAGE_PREVENTION';
	donor_id: number;
	donor_name: string;
	recipient_id: number;
	recipient_name: string;
	quantity: number;
	binding_constraint: string | null;
	checks: ConstraintCheck[];
	arrival_date: string | null;
	transit_days: number | null;
	transport_cost: number | null;
}

export interface BriefContent {
	headline: string;
	situation: string;
	evidence: string[];
	risk: { level: RiskLevel; statement: string };
	opportunity: string;
	recommended_action: string;
	expected_outcome: string;
	supporting_calculations: { label: string; formula: string; value: string }[];
	approval: { requires_approval: boolean; approver_roles: string[]; statement: string };
	confidence: ConfidenceDetail;
	counterfactual: ScenarioSummary[];
	transfer?: BriefTransfer | null;
	disclaimer: string;
	as_of: string;
	simulated_data: boolean;
	narrative_source: 'DETERMINISTIC' | 'LLM';
	plain_summary: string | null;
	deterministic_narrative?: Record<string, string> | null;
	llm: {
		status: 'ACCEPTED' | 'REJECTED_BY_GUARD' | 'REFUSED' | 'ERROR' | 'DISABLED';
		model: string | null;
		served_model: string | null;
		duration_ms: number | null;
		violations: string[];
		error: string | null;
		proposed_fields: Record<string, string> | null;
	} | null;
}

export interface ScenarioSummary {
	key: string;
	label: string;
	unmet_demand_units: number;
	risk: RiskLevel;
	projected_wastage_units: number;
	horizon_days: number;
}

export interface Brief {
	id: number;
	facility: Ref;
	medicine: MedicineRef;
	recommendation_id: number | null;
	forecast_run_id: number;
	generator: 'DETERMINISTIC' | 'LLM';
	model: string | null;
	confidence: ConfidenceLevel;
	headline: string;
	created_by: number | null;
	created_at: string;
	content: BriefContent | null;
	structured_input: Record<string, unknown> | null;
}

// --- Simulation ----------------------------------------------------------------------------------

export interface SimulationOverrides {
	recipient_daily_demand?: number | null;
	recipient_demand_multiplier?: number | null;
	recipient_usable_stock?: number | null;
	recipient_safety_stock?: number | null;
	supplier_lead_time_days?: number | null;
	donor_usable_stock?: number | null;
	donor_safety_stock?: number | null;
	donor_expiry_shift_days?: number | null;
	transfer_quantity?: number | null;
	handling_buffer_days?: number | null;
	horizon_days?: number;
}

export interface ScenarioOutcome {
	key: 'DO_NOTHING' | 'REDISTRIBUTE' | 'PROCURE' | 'COMBINED';
	label: string;
	unavailable?: boolean;
	reason?: string;
	recipient: {
		days_until_stockout: number | null;
		stockout_date: string | null;
		cover_days: number | null;
		risk: RiskLevel;
		unmet_demand_units: number;
		days_short: number;
		min_stock: number;
		closing_stock: number;
		below_safety_stock_days: number;
		safety_stock: number;
		projected_wastage_units: number;
	};
	donor: {
		facility_id: number;
		usable_stock: number;
		min_stock_protection: number;
		protection_days: number;
		safety_stock: number;
		safety_stock_respected: boolean;
		risk: RiskLevel;
		days_until_stockout: number | null;
		projected_wastage_units: number;
	} | null;
	transfer: TransferCandidate | null;
	procurement: { quantity: number; lead_time_days: number; arrival_date: string; priority: string; reason: string; spend: number } | null;
	transport_cost: number;
	objective: number;
	trajectory: { date: string; recipient_stock: number; recipient_unmet: number; donor_stock: number | null }[];
}

export interface SimulationResult {
	as_of: string;
	horizon_days: number;
	recipient_id: number;
	medicine_id: number;
	donor_id: number | null;
	donor_auto_selected: boolean;
	unit_cost: number;
	baseline_values: Record<string, number>;
	applied_overrides: SimulationOverrides;
	scenarios: ScenarioOutcome[];
	best_scenario: string;
	objective_formula: string;
	simulated: boolean;
	recipient_name: string;
	donor_name: string | null;
	medicine: { id: number; name: string; unit: string; unit_cost: number };
	forecast_run_id: number;
	duration_ms: number;
	note: string;
}

export interface Scenario {
	id: number;
	name: string;
	description: string;
	facility: Ref;
	medicine: MedicineRef;
	donor_facility: Ref | null;
	parameters: SimulationOverrides;
	is_preset: boolean;
	created_by: number | null;
	created_at: string;
	last_run_at: string | null;
	best_scenario: string | null;
	last_result: SimulationResult | null;
}

// --- Dashboard & analytics -----------------------------------------------------------------------

export interface ActivityItem {
	id: number;
	action: string;
	entity_type: string;
	entity_id: string | null;
	user_name: string;
	created_at: string;
	details: Record<string, unknown>;
}

export interface DashboardData {
	as_of: string;
	simulated_data: boolean;
	forecast_run: { id: number; created_at: string; trigger: string; model_version: string; series_count: number; duration_ms: number };
	kpis: {
		facilities: number;
		medicines: number;
		series: number;
		risk_counts: RiskCounts;
		below_safety_stock: number;
		unmet_demand_30d_units: number | null;
		series_with_quality_issues: number | null;
		expiry_value_at_risk: number;
		expiry_units_at_risk: number;
		near_expiry_batches: number;
		expired_batches: number;
		open_transfer_recommendations: { count: number; units: number };
		open_procurement_recommendations: { count: number; units: number; estimated_value: number };
		transfers_pending_approval: number;
		transfers_in_transit: number;
		transfers_completed: number;
		open_purchase_orders: { count: number; value: number };
		forecast_wape: number | null;
		confidence_counts: Partial<Record<ConfidenceLevel, number>>;
	};
	at_risk: SeriesRow[];
	facilities: {
		facility_id: number;
		facility_code: string;
		facility_name: string;
		type: string;
		region: string;
		latitude: number;
		longitude: number;
		has_cold_chain: boolean;
		series: number;
		risk_counts: RiskCounts;
		below_safety_stock: number;
		expiry_value_at_risk: number;
		expiry_units_at_risk: number;
	}[];
	activity: ActivityItem[];
}

export interface AnalyticsData {
	as_of: string;
	simulated_data: boolean;
	risk_trend: { run_id: number; created_at: string; trigger: string; risk_counts: RiskCounts; unmet_demand_30d_units: number | null; below_safety_stock: number | null }[];
	risk_matrix: ({ facility_id: number; facility_name: string; facility_code: string } & RiskCounts)[];
	consumption: {
		daily: { date: string; units: number }[];
		by_therapeutic_class_30d: { therapeutic_class: string; units_30d: number; value_30d: number }[];
	};
	expiry: { by_status: Record<ExpiryStatus, ExpiryBucket>; by_facility: ExpiryOverview['by_facility'] };
	transfers: {
		by_status: Partial<Record<TransferStatus, number>>;
		by_mode: Record<string, number>;
		units_moved: number;
		units_committed: number;
		transport_cost: number;
		predicted_wastage_avoided_units: number;
		predicted_unmet_demand_avoided_units: number;
	};
	procurement: {
		orders_by_status: Partial<Record<OrderStatus, { count: number; units: number; value: number }>>;
		overdue_open_orders: number;
		open_recommendations: { type: RecommendationType; priority: Priority; count: number }[];
	};
	forecast_accuracy: {
		holdout_days: number;
		production_method: string;
		best_method_by_wape: string;
		methods: { method: string; mae: number; wape: number; bias: number; series_evaluated: number }[];
		stockout_detection: {
			horizon_days: number;
			true_positive: number;
			false_positive: number;
			false_negative: number;
			true_negative: number;
			precision: number | null;
			recall: number | null;
			method: string;
		};
	} | null;
	data_quality: { series_with_quality_issues: number | null; confidence_counts: Partial<Record<ConfidenceLevel, number>> };
}

export interface EngineParameters {
	risk: { critical_max_days: number; high_max_days: number; medium_max_days: number };
	expiry: { critical_max_days: number; high_max_days: number; medium_max_days: number };
	forecast: Record<string, number | string | boolean>;
	transfer: Record<string, number | string | boolean | string[]>;
	governance: { inventory_manager_can_approve: boolean; require_separate_approver: boolean };
}

export interface SettingsData {
	engine_parameters: EngineParameters;
	simulation_date: string;
	seed: number;
	environment: string;
	llm_narration: NarrationStatus;
}

// --- Forecast accuracy (backtest) ----------------------------------------------------------------

export interface MethodScore {
	method: string;
	mae: number | null;
	wape: number | null;
	bias: number | null;
	series_evaluated: number;
}

export interface BacktestSummary {
	forecast_run_id: number;
	as_of: string;
	holdout_days: number;
	production_method: string;
	best_method_by_wape: string | null;
	production: MethodScore | null;
	methods: MethodScore[];
	stockout_detection: {
		horizon_days: number;
		true_positive: number;
		false_positive: number;
		false_negative: number;
		true_negative: number;
		precision: number | null;
		recall: number | null;
		method: string;
	};
	basis: string;
	definitions: Record<string, string>;
	simulated_data: boolean;
}

// --- Procurement planner -------------------------------------------------------------------------

export interface ProcurementRow {
	id: number;
	status: RecommendationStatus;
	priority: Priority;
	facility: Ref;
	medicine: MedicineRef;
	/** Order quantity the engine needs before any transfer is counted. */
	gross_need: number;
	/** Units that open transfer recommendations could supply instead of buying. */
	transfer_offset: number;
	/** What is left to buy if those transfers are approved. */
	net_order: number;
	supplier: { id: number | null; name: string | null } | null;
	lead_time_days: number | null;
	days_until_stockout: number | null;
	order_by_date: string | null;
	/** Days of stock-out that the supplier lead time makes unavoidable. */
	days_short: number;
	estimated_value: number;
	net_estimated_value: number;
	explanation: string;
	created_at: string;
}

export interface ProcurementDetail extends ProcurementRow {
	evidence: RecommendationEvidence;
	transfers: { id: number; status: RecommendationStatus; quantity: number; source_facility: Ref | null; title: string }[];
	purchase_order: { id: number; po_number: string; status: OrderStatus } | null;
	dismissal: { reason: string; by: number; at: string } | null;
	simulated_data: boolean;
}
