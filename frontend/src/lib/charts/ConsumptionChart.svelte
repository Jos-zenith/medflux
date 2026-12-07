<script lang="ts">
	import { fmtDate, fmtInt, fmtNum, fmtShortDate } from '$lib/format';
	import ChartFrame from './ChartFrame.svelte';
	import EChart from './EChart.svelte';
	import { SAFETY, SERIES, axisTooltip, barSeries, baseGrid, categoryAxis, ink2, tooltipHtml, valueAxis } from './theme';

	interface Props {
		points: { date: string; quantity: number | null }[];
		forecast?: number | null;
		unit: string;
		title?: string;
		height?: number;
		dim?: boolean;
	}

	let { points, forecast = null, unit, title = 'Daily consumption', height = 220, dim = false }: Props = $props();
	const missing = $derived(points.filter((p) => p.quantity === null).length);

	const option = $derived({
		grid: baseGrid({ top: 24 }),
		tooltip: axisTooltip((params: { dataIndex: number }[]) => {
			const p = points[params[0].dataIndex];
			return tooltipHtml(fmtDate(p.date), [
				{ color: SERIES[0], value: p.quantity === null ? 'No record' : `${fmtInt(p.quantity)} ${unit}`, label: 'Dispensed' },
				...(forecast !== null ? [{ color: SAFETY, value: fmtNum(forecast, 2), label: 'Current forecast / day', dashed: true }] : [])
			]);
		}),
		xAxis: categoryAxis(points.map((p) => fmtShortDate(p.date))),
		yAxis: valueAxis(),
		series: [
			barSeries('Dispensed', points.map((p) => p.quantity), SERIES[0], false, {
				barCategoryGap: '20%',
				itemStyle: { color: SERIES[0], borderRadius: [2, 2, 0, 0] },
				markLine:
					forecast !== null
						? {
								symbol: 'none',
								silent: true,
								label: { formatter: `Forecast ${fmtNum(forecast, 1)}/day`, color: ink2, fontSize: 11, position: 'insideEndTop' },
								lineStyle: { color: SAFETY, type: 'dashed', width: 1 },
								data: [{ yAxis: forecast }]
							}
						: undefined
			})
		]
	});
</script>

<ChartFrame
	{title}
	subtitle={missing ? `${missing} day(s) without a record are shown as gaps, never as zero` : `${points.length} days of dispensing records`}
	legend={forecast !== null
		? [
				{ label: 'Dispensed per day', color: SERIES[0], shape: 'rect' },
				{ label: 'Current forecast', color: SAFETY, shape: 'dashed' }
			]
		: []}
	{dim}
	columns={[
		{ key: 'date', label: 'Date', format: (v) => fmtDate(v as string) },
		{ key: 'quantity', label: `Dispensed (${unit})`, numeric: true, format: (v) => (v === null ? 'No record' : fmtInt(v as number)) }
	]}
	rows={[...points].reverse() as unknown as Record<string, unknown>[]}
>
	<EChart {option} {height} label="{title} for the last {points.length} days" />
</ChartFrame>
