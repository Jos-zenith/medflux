<script lang="ts">
	import { goto } from '$app/navigation';
	import type { DashboardData, Recommendation, RiskLevel } from '$lib/api/types';
	import { fmtInt, fmtValue } from '$lib/format';
	import ChartFrame from './ChartFrame.svelte';
	import EChart from './EChart.svelte';
	import { RISK_COLOR, SERIES, escapeHtml, ink, ink2, itemTooltip, surface, tooltipHtml } from './theme';

	interface Props {
		facilities: DashboardData['facilities'];
		transfers?: Recommendation[];
		height?: number;
	}
	let { facilities, transfers = [], height = 360 }: Props = $props();

	function worst(counts: Record<RiskLevel, number>): RiskLevel {
		return (['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'] as RiskLevel[]).find((l) => counts[l] > 0) ?? 'LOW';
	}

	const byId = $derived(new Map(facilities.map((f) => [f.facility_id, f])));
	const lons = $derived(facilities.map((f) => f.longitude));
	const lats = $derived(facilities.map((f) => f.latitude));
	const pad = 0.12;
	const midLon = $derived([...lons].sort((a, b) => a - b)[Math.floor(lons.length / 2)] ?? 0);

	const option = $derived({
		grid: { left: 8, right: 8, top: 8, bottom: 8 },
		xAxis: { type: 'value', show: false, min: Math.min(...lons) - pad * 2.4, max: Math.max(...lons) + pad * 2.4 },
		yAxis: { type: 'value', show: false, min: Math.min(...lats) - pad, max: Math.max(...lats) + pad },
		tooltip: itemTooltip((params: { seriesType: string; data: { id?: number; transfer?: Recommendation } }) => {
			if (params.seriesType === 'lines' && params.data.transfer) {
				const t = params.data.transfer;
				return tooltipHtml(`${t.source_facility?.name ?? ''} → ${t.facility.name}`, [
					{ color: SERIES[0], value: `${fmtInt(t.quantity)} ${t.medicine.unit}`, label: t.medicine.name },
					{ value: t.priority.toLowerCase(), label: 'priority (proposed, awaiting a person)' }
				]);
			}
			const f = byId.get(params.data.id ?? -1);
			if (!f) return '';
			return tooltipHtml(f.facility_name, [
				{ color: RISK_COLOR.CRITICAL, value: String(f.risk_counts.CRITICAL), label: 'critical series' },
				{ color: RISK_COLOR.HIGH, value: String(f.risk_counts.HIGH), label: 'high-risk series' },
				{ value: fmtValue(f.expiry_value_at_risk), label: 'expiry value at risk' },
				{ value: f.has_cold_chain ? 'Yes' : 'No', label: `cold chain · ${escapeHtml(f.region)}` }
			]);
		}),
		series: [
			{
				type: 'lines',
				coordinateSystem: 'cartesian2d',
				z: 1,
				symbol: ['none', 'arrow'],
				symbolSize: 7,
				lineStyle: { color: SERIES[0], width: 1.5, opacity: 0.75, curveness: 0.18 },
				emphasis: { lineStyle: { width: 2.5, opacity: 1 } },
				data: transfers
					.filter((t) => t.source_facility && byId.has(t.source_facility.id) && byId.has(t.facility.id))
					.map((t) => {
						const a = byId.get(t.source_facility!.id)!;
						const b = byId.get(t.facility.id)!;
						return { coords: [[a.longitude, a.latitude], [b.longitude, b.latitude]], transfer: t };
					})
			},
			{
				type: 'scatter',
				z: 2,
				symbolSize: 14,
				data: facilities.map((f) => ({
					id: f.facility_id,
					value: [f.longitude, f.latitude],
					itemStyle: { color: RISK_COLOR[worst(f.risk_counts)], borderColor: surface, borderWidth: 2 },
					label: {
						show: true,
						position: f.longitude < midLon ? 'left' : 'right',
						distance: 6,
						formatter: `{code|${f.facility_code}} {name|${f.facility_name.split(' ')[0]}}`,
						rich: { code: { color: ink, fontWeight: 600, fontSize: 11 }, name: { color: ink2, fontSize: 11 } }
					}
				})),
				labelLayout: { moveOverlap: 'shiftY', hideOverlap: false },
				labelLine: { show: true, lineStyle: { color: '#c4bfb2', width: 1 } },
				emphasis: { scale: 1.3 }
			}
		]
	});
</script>

<ChartFrame
	title="Network map"
	subtitle="Facilities by worst risk level; arrows are open transfer recommendations"
	legend={[
		{ label: 'Critical', color: RISK_COLOR.CRITICAL, shape: 'rect' },
		{ label: 'High', color: RISK_COLOR.HIGH, shape: 'rect' },
		{ label: 'Medium', color: RISK_COLOR.MEDIUM, shape: 'rect' },
		{ label: 'Low', color: RISK_COLOR.LOW, shape: 'rect' },
		...(transfers.length ? [{ label: 'Proposed transfer', color: SERIES[0] }] : [])
	]}
	columns={[
		{ key: 'facility_code', label: 'Code' },
		{ key: 'facility_name', label: 'Facility' },
		{ key: 'worst', label: 'Worst risk' },
		{ key: 'critical', label: 'Critical', numeric: true },
		{ key: 'high', label: 'High', numeric: true },
		{ key: 'expiry', label: 'Expiry value at risk', numeric: true }
	]}
	rows={facilities.map((f) => ({
		facility_code: f.facility_code,
		facility_name: f.facility_name,
		worst: worst(f.risk_counts),
		critical: f.risk_counts.CRITICAL,
		high: f.risk_counts.HIGH,
		expiry: fmtValue(f.expiry_value_at_risk)
	}))}
>
	<EChart
		{option}
		{height}
		label="Map of {facilities.length} facilities coloured by worst stock-out risk"
		onselect={(p) => {
			const id = (p.data as { id?: number })?.id;
			if (id) goto(`/facilities/${id}`);
		}}
	/>
</ChartFrame>
