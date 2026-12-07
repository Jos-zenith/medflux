/** Formatting helpers. Large standalone numbers use proportional figures; tables add tabular-nums. */

const intFmt = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 0 });
const compactFmt = new Intl.NumberFormat('en-GB', { notation: 'compact', maximumFractionDigits: 1 });

export function fmtInt(value: number | null | undefined): string {
	if (value === null || value === undefined || Number.isNaN(value)) return '—';
	return intFmt.format(Math.round(value));
}

export function fmtNum(value: number | null | undefined, digits = 1): string {
	if (value === null || value === undefined || Number.isNaN(value)) return '—';
	return new Intl.NumberFormat('en-GB', { minimumFractionDigits: 0, maximumFractionDigits: digits }).format(value);
}

export function fmtFixed(value: number | null | undefined, digits = 2): string {
	if (value === null || value === undefined || Number.isNaN(value)) return '—';
	return new Intl.NumberFormat('en-GB', { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
}

export function fmtCompact(value: number | null | undefined): string {
	if (value === null || value === undefined || Number.isNaN(value)) return '—';
	return Math.abs(value) < 10000 ? intFmt.format(Math.round(value)) : compactFmt.format(value);
}

/** Notional simulated cost units (no currency is modelled). */
export function fmtValue(value: number | null | undefined): string {
	if (value === null || value === undefined || Number.isNaN(value)) return '—';
	return new Intl.NumberFormat('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value);
}

export function fmtPct(value: number | null | undefined, digits = 0): string {
	if (value === null || value === undefined || Number.isNaN(value)) return '—';
	return `${(value * 100).toFixed(digits)}%`;
}

/** 'vial' → 'vials', 'pack (24)' → 'packs (24)'; singular when the value rounds to 1. */
export function pluralUnit(unit: string, value: number): string {
	if (Math.abs(Math.round(value)) === 1) return unit;
	const match = /^(\S+)(.*)$/.exec(unit);
	if (!match) return unit;
	const [, head, rest] = match;
	if (head.endsWith('s')) return unit;
	const plural = /(ch|sh|x)$/.test(head) ? `${head}es` : `${head}s`;
	return plural + rest;
}

export function fmtQty(value: number | null | undefined, unit: string, digits = 0): string {
	if (value === null || value === undefined) return '—';
	return `${digits ? fmtNum(value, digits) : fmtInt(value)} ${pluralUnit(unit, value)}`;
}

const dateFmt = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const shortFmt = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
const dateTimeFmt = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

function parseDate(value: string): Date {
	return /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T00:00:00Z`) : new Date(value);
}

export function fmtDate(value: string | null | undefined): string {
	return value ? dateFmt.format(parseDate(value)) : '—';
}

export function fmtShortDate(value: string | null | undefined): string {
	return value ? shortFmt.format(parseDate(value)) : '—';
}

export function fmtDateTime(value: string | null | undefined): string {
	return value ? dateTimeFmt.format(parseDate(value)) : '—';
}

export function fmtDays(value: number | null | undefined): string {
	if (value === null || value === undefined) return 'beyond horizon';
	return `${fmtInt(value)} ${Math.round(value) === 1 ? 'day' : 'days'}`;
}

export function titleCase(value: string): string {
	return value
		.toLowerCase()
		.split('_')
		.map((w) => w.charAt(0).toUpperCase() + w.slice(1))
		.join(' ');
}

export function sentenceCase(value: string): string {
	const text = value.toLowerCase().replaceAll('_', ' ');
	return text.charAt(0).toUpperCase() + text.slice(1);
}

export const FLAG_LABELS: Record<string, string> = {
	MISSING_DATA: 'Missing records',
	DEMAND_SPIKE: 'Demand spike',
	NO_HISTORY: 'No history',
	INSUFFICIENT_HISTORY: 'Insufficient history',
	LIMITED_HISTORY: 'Limited history',
	STALE_DATA: 'Stale data',
	HIGH_VOLATILITY: 'Volatile demand',
	MODEL_FALLBACK: 'Model fallback',
	WEIGHTED_MA_FALLBACK: 'Moving-average fallback'
};

export function flagLabel(code: string): string {
	return FLAG_LABELS[code] ?? sentenceCase(code);
}

export const ACTION_LABELS: Record<string, string> = {
	FORECAST_RUN: 'Forecasts recalculated',
	TRANSFER_PROPOSED: 'Transfer proposed',
	TRANSFER_APPROVED: 'Transfer approved',
	TRANSFER_REJECTED: 'Transfer rejected',
	TRANSFER_COMPLETED: 'Transfer completed',
	TRANSFER_CANCELLED: 'Transfer cancelled',
	REDISTRIBUTION_RUN: 'Redistribution engine run',
	PROCUREMENT_RUN: 'Procurement engine run',
	PURCHASE_ORDER_CREATED: 'Purchase order raised',
	PURCHASE_ORDER_UPDATED: 'Purchase order updated',
	RECOMMENDATION_DISMISSED: 'Recommendation dismissed',
	DECISION_BRIEF_GENERATED: 'Decision brief generated',
	CONSUMPTION_RECORDED: 'Consumption recorded',
	STOCK_RECEIVED: 'Stock received',
	RESERVATION_CREATED: 'Stock reserved',
	RESERVATION_RELEASED: 'Reservation released',
	SIMULATION_RUN: 'Scenario simulated',
	SIMULATION_RESET: 'Demo environment reset',
	SCENARIO_CREATED: 'Scenario saved',
	SCENARIO_UPDATED: 'Scenario updated',
	SCENARIO_DELETED: 'Scenario deleted',
	SETTINGS_UPDATED: 'Engine settings changed',
	STOCK_POLICY_UPDATED: 'Stock policy changed',
	DATASET_SEEDED: 'Simulated dataset generated',
	LOGIN: 'Signed in',
	LOGIN_FAILED: 'Failed sign-in',
	USER_CREATED: 'User created',
	USER_UPDATED: 'User updated'
};

export function actionLabel(action: string): string {
	return ACTION_LABELS[action] ?? sentenceCase(action);
}
