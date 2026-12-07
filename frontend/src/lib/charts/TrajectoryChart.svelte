<script lang="ts">
	import type { TrajectoryPoint } from '$lib/api/types';
	import { fmtDate, fmtNum, fmtShortDate } from '$lib/format';
	import ChartFrame from './ChartFrame.svelte';
	import EChart from './EChart.svelte';
	import { RISK_COLOR, SAFETY, SERIES, type TooltipRow, axisTooltip, baseGrid, categoryAxis, ink2, lineSeries, tooltipHtml, valueAxis } from './theme';

	interface Props {
		trajectory: TrajectoryPoint[];
		safetyStock: number;
		unit: string;
		stockoutDate?: string | null;
		title?: string;
		subtitle?: string;
		height?: number;
		days?: number;
		dim?: boolean;
	}

	let { trajectory, safetyStock, unit, stockoutDate = null, title = 'Projected usable stock', subtitle, height = 240, days = 45, dim = false }: Props =
		$props();

	const points = $derived(trajectory.slice(0, days));
	const hasUnmet = $derived(points.some((p) => p.unmet > 0.005));

	const option = $derived({
		grid: baseGrid({ top: 24 }),
		tooltip: axisTooltip((params: { dataIndex: number }[]) => {
			const p = points[params[0].dataIndex];
			const rows: TooltipRow[] = [
				{ color: SERIES[0], value: `${fmtNum(p.closing, 1)} ${unit}`, label: 'Closing stock' },
				{ color: SAFETY, value: `${fmtNum(safetyStock, 0)}`, label: 'Safety stock', dashed: true }
			];
			if (p.unmet > 0.005) rows.push({ color: RISK_COLOR.CRITICAL, value: fmtNum(p.unmet, 1), label: 'Unmet demand' });
			if (p.received > 0) rows.push({ value: `+${fmtNum(p.received, 0)}`, label: 'Inbound received' });
			if (p.expired > 0) rows.push({ value: fmtNum(p.expired, 0), label: 'Expired' });
			return tooltipHtml(fmtDate(p.date), rows);
		}),
		xAxis: categoryAxis(points.map((p) => fmtShortDate(p.date))),
		yAxis: valueAxis(),
		series: [
			lineSeries('Safety stock', points.map(() => safetyStock), SAFETY, {
				lineStyle: { width: 1, color: SAFETY, type: 'dashed' },
				silent: true,
				z: 1
			}),
			...(hasUnmet
				? [
						lineSeries('Unmet demand', points.map((p) => Number(p.unmet.toFixed(2))), RISK_COLOR.CRITICAL, {
							step: 'end',
							z: 2,
							areaStyle: { color: RISK_COLOR.CRITICAL, opacity: 0.1 }
						})
					]
				: []),
			lineSeries('Closing stock', points.map((p) => Number(p.closing.toFixed(2))), SERIES[0], {
				z: 3,
				areaStyle: { color: SERIES[0], opacity: 0.08 },
				markLine:
					stockoutDate && points.some((p) => p.date === stockoutDate)
						? {
								symbol: 'none',
								silent: true,
								data: [{ xAxis: fmtShortDate(stockoutDate) }],
								label: { formatter: `Stock-out ${fmtShortDate(stockoutDate)}`, color: ink2, fontSize: 11, position: 'insideEndTop' },
								lineStyle: { color: RISK_COLOR.CRITICAL, type: 'solid', width: 1 }
							}
						: undefined
			})
		]
	});

	const legend = $derived([
		{ label: 'Projected usable stock', color: SERIES[0] },
		...(hasUnmet ? [{ label: 'Unmet demand per day', color: RISK_COLOR.CRITICAL }] : []),
		{ label: 'Safety stock', color: SAFETY, shape: 'dashed' as const }
	]);
</script>

<ChartFrame
	{title}
	subtitle={subtitle ?? `Day-by-day FEFO projection, next ${points.length} days`}
	{legend}
	{dim}
	columns={[
		{ key: 'date', label: 'Date', format: (v) => fmtDate(v as string) },
		{ key: 'closing', label: 'Closing stock', numeric: true, format: (v) => fmtNum(v as number, 1) },
		{ key: 'unmet', label: 'Unmet demand', numeric: true, format: (v) => fmtNum(v as number, 1) },
		{ key: 'received', label: 'Received', numeric: true, format: (v) => fmtNum(v as number, 0) },
		{ key: 'expired', label: 'Expired', numeric: true, format: (v) => fmtNum(v as number, 0) }
	]}
	rows={points as unknown as Record<string, unknown>[]}
>
	<EChart {option} {height} label="{title}: projected stock against safety stock {safetyStock}" />
</ChartFrame>
