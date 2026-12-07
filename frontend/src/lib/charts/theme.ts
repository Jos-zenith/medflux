/**
 * Chart tokens and option builders, following the dataviz method:
 * thin marks (2px lines, ≤24px bars with 4px data-ends), solid hairline grid, values-first tooltips
 * with line keys, a surface-coloured gap between touching fills, and text that never wears series colour.
 * Categorical slots (validated on the #fcfbf7 panel): fixed order, never cycled.
 */
import type { RiskLevel } from '$lib/api/types';

export const surface = '#fcfbf7';
export const ink = '#1b2328';
export const ink2 = '#56616a';
export const grid = '#e7e4db';
export const baseline = '#c4bfb2';

export const SERIES = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'];

export const RISK_COLOR: Record<RiskLevel, string> = {
	CRITICAL: '#b71727',
	HIGH: '#d16d23',
	MEDIUM: '#d7b022',
	LOW: '#448247'
};

/** Neutral for "do nothing" / reference marks and de-emphasised series. */
export const NEUTRAL = '#8b949b';
export const SAFETY = '#56616a';

export function escapeHtml(value: unknown): string {
	return String(value ?? '')
		.replaceAll('&', '&amp;')
		.replaceAll('<', '&lt;')
		.replaceAll('>', '&gt;')
		.replaceAll('"', '&quot;')
		.replaceAll("'", '&#39;');
}

const axisLabel = { color: ink2, fontSize: 11, fontFamily: 'system-ui, -apple-system, "Segoe UI", sans-serif' };

export function categoryAxis(data: string[], extra: Record<string, unknown> = {}) {
	return {
		type: 'category',
		data,
		axisLine: { lineStyle: { color: baseline, width: 1 } },
		axisTick: { show: false },
		axisLabel: { ...axisLabel, hideOverlap: true },
		...extra
	};
}

export function valueAxis(extra: Record<string, unknown> = {}) {
	return {
		type: 'value',
		axisLine: { show: false },
		axisTick: { show: false },
		splitLine: { lineStyle: { color: grid, width: 1, type: 'solid' } },
		axisLabel: {
			...axisLabel,
			formatter: (v: number) => (Math.abs(v) >= 10000 ? `${Math.round(v / 1000)}K` : v.toLocaleString('en-GB'))
		},
		...extra
	};
}

export function baseGrid(extra: Record<string, unknown> = {}) {
	return { left: 4, right: 16, top: 16, bottom: 4, containLabel: true, ...extra };
}

export interface TooltipRow {
	color?: string;
	value: string;
	label: string;
	dashed?: boolean;
}

/** Values lead, labels follow; each row keyed by a short stroke of its series colour. */
export function tooltipHtml(title: string, rows: TooltipRow[]): string {
	const lines = rows
		.map(
			(r) =>
				`<div style="display:flex;align-items:center;gap:8px;margin-top:3px">` +
				(r.color
					? `<span style="display:inline-block;width:14px;height:0;border-top:2px ${r.dashed ? 'dashed' : 'solid'} ${r.color}"></span>`
					: '<span style="display:inline-block;width:14px"></span>') +
				`<strong style="font-variant-numeric:tabular-nums;color:${ink}">${escapeHtml(r.value)}</strong>` +
				`<span style="color:${ink2}">${escapeHtml(r.label)}</span></div>`
		)
		.join('');
	return `<div style="font-size:12px;line-height:1.35"><div style="color:${ink2};font-weight:600">${escapeHtml(title)}</div>${lines}</div>`;
}

export const tooltipBase = {
	backgroundColor: 'rgba(252,251,247,0.97)',
	borderColor: '#b9b4a6',
	borderWidth: 1,
	padding: [8, 10],
	textStyle: { color: ink, fontSize: 12 },
	extraCssText: 'box-shadow:0 10px 24px -12px rgba(27,35,40,.35);border-radius:6px;',
	confine: true
};

export function axisTooltip(formatter: (params: any) => string) {
	return {
		...tooltipBase,
		trigger: 'axis',
		axisPointer: { type: 'line', lineStyle: { color: baseline, width: 1, type: 'solid' } },
		formatter
	};
}

export function itemTooltip(formatter: (params: any) => string) {
	return { ...tooltipBase, trigger: 'item', formatter };
}

export function lineSeries(name: string, data: (number | null)[], color: string, extra: Record<string, unknown> = {}) {
	return {
		name,
		type: 'line',
		data,
		color,
		showSymbol: false,
		symbol: 'circle',
		symbolSize: 8,
		connectNulls: false,
		lineStyle: { width: 2, color, cap: 'round', join: 'round' },
		itemStyle: { color, borderColor: surface, borderWidth: 2 },
		emphasis: { focus: 'none', scale: true },
		...extra
	};
}

export function barSeries(name: string, data: unknown[], color: string, horizontal = false, extra: Record<string, unknown> = {}) {
	return {
		name,
		type: 'bar',
		data,
		color,
		barMaxWidth: 24,
		itemStyle: { color, borderRadius: horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0] },
		emphasis: { itemStyle: { opacity: 0.85 } },
		...extra
	};
}

/** Stacked segment: the surface-coloured border is the 2px gap between touching fills, not an outline. */
export function stackSeries(name: string, data: unknown[], color: string, stack: string, horizontal = false, top = false) {
	return {
		name,
		type: 'bar',
		stack,
		data,
		color,
		barMaxWidth: 24,
		itemStyle: {
			color,
			borderColor: surface,
			borderWidth: 1,
			borderRadius: top ? (horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]) : 0
		},
		emphasis: { itemStyle: { opacity: 0.85 } }
	};
}
