<script lang="ts">
	import { ArrowUpRight, FlaskConical, Sparkles, TriangleExclamationPoint } from '@lucide/svelte';
	import type { StockoutDetail } from '$lib/api/types';
	import TrajectoryChart from '$lib/charts/TrajectoryChart.svelte';
	import { fmtDate, fmtDateTime, fmtDays, fmtInt, fmtNum, fmtPct, flagLabel, pluralUnit } from '$lib/format';
	import ConfidenceBadge from './ConfidenceBadge.svelte';
	import RiskBadge from './RiskBadge.svelte';

	let { detail, compact = false }: { detail: StockoutDetail; compact?: boolean } = $props();

	const c = $derived(detail.calculation);
	const adc = $derived(c.average_daily_consumption);
	const unit = $derived(detail.unit);
</script>

<div class="space-y-5">
	<div class="flex flex-wrap items-center gap-2">
		<RiskBadge level={detail.risk_level} />
		<ConfidenceBadge level={detail.confidence} />
		{#if c.backtest_wape !== null}
			<span
				class="chip tnum"
				title="How far this series’ forecast was from its own actual demand over a held-out recent window (WAPE, lower is better). Confidence is a rating that uses this error together with data quality; the error itself is the measured accuracy."
			>
				Backtest error {fmtPct(c.backtest_wape)} WAPE
			</span>
		{/if}
		{#each detail.data_quality.flags as flag (flag.code + flag.message)}
			<span class="chip" title={flag.message}>
				<TriangleExclamationPoint size={11} class={flag.severity === 'critical' ? 'text-risk-critical' : 'text-risk-high'} />
				{flagLabel(flag.code)}
			</span>
		{/each}
		<span class="ml-auto text-xs text-ink-2">Forecast run #{detail.run_id} · as of {fmtDate(detail.as_of_date)}</span>
	</div>

	<dl class="grid grid-cols-2 gap-px overflow-hidden rounded border border-line bg-line sm:grid-cols-3 lg:grid-cols-6">
		{#each [
			{ label: 'Usable stock', value: fmtInt(detail.usable_stock), sub: pluralUnit(unit, detail.usable_stock) },
			{ label: 'Forecast demand', value: fmtNum(detail.forecast_daily_demand, 2), sub: `${unit} / day · ${detail.method}` },
			{ label: 'Days of cover', value: fmtNum(detail.days_of_cover, 1), sub: 'usable ÷ demand' },
			{ label: 'Projected stock-out', value: detail.projected_stockout_date ? fmtDate(detail.projected_stockout_date) : 'None', sub: detail.days_until_stockout !== null ? `in ${fmtDays(detail.days_until_stockout)}` : `beyond ${c.projection.horizon_days}-day horizon` },
			{ label: 'Safety stock', value: fmtInt(detail.safety_stock), sub: detail.below_safety_stock ? 'currently below' : 'currently above' },
			{ label: 'Supplier lead time', value: `${c.lead_time_days} d`, sub: 'from stock policy' }
		] as item (item.label)}
			<div class="bg-panel px-3 py-2.5">
				<dt class="text-xs text-ink-2">{item.label}</dt>
				<dd class="mt-0.5 text-lg leading-tight font-semibold">{item.value}</dd>
				<dd class="text-xs text-ink-2">{item.sub}</dd>
			</div>
		{/each}
	</dl>

	<div class="rounded border border-sage-300 bg-sage-50 px-4 py-3">
		<p class="eyebrow !text-sage-700">Recommended action (deterministic rule)</p>
		<p class="mt-1 text-sm">{c.recommended_action}</p>
	</div>

	<TrajectoryChart
		trajectory={c.trajectory}
		safetyStock={detail.safety_stock}
		{unit}
		stockoutDate={detail.projected_stockout_date}
		height={compact ? 220 : 260}
	/>

	<section>
		<h3 class="panel-title mb-2">How this prediction was calculated</h3>
		<ol class="space-y-3 text-sm">
			<li class="rounded border border-line bg-panel p-3">
				<p class="font-semibold">1 · Usable stock</p>
				<p class="formula mt-1.5">{c.usable_stock.formula}</p>
				<p class="mt-1.5 tnum">
					{fmtInt(c.usable_stock.physical_non_expired)} physical − {fmtInt(c.usable_stock.reserved_clinical)} reserved − {fmtInt(c.usable_stock.committed_outbound)} committed
					= <strong>{fmtInt(c.usable_stock.value)}</strong>
					{#if c.usable_stock.expired_excluded > 0}<span class="text-ink-2"> ({fmtInt(c.usable_stock.expired_excluded)} expired units excluded)</span>{/if}
				</p>
			</li>
			<li class="rounded border border-line bg-panel p-3">
				<p class="font-semibold">2 · Demand forecast · {c.forecast.method}</p>
				<div class="mt-1.5 grid gap-x-6 gap-y-1 sm:grid-cols-2">
					<p class="tnum">7-day average <strong>{fmtNum(adc.adc_7, 2)}</strong></p>
					<p class="tnum">14-day average <strong>{fmtNum(adc.adc_14, 2)}</strong></p>
					<p class="tnum">30-day average <strong>{fmtNum(adc.adc_30, 2)}</strong></p>
					<p class="tnum">Weighted moving average <strong>{fmtNum(adc.weighted_ma, 2)}</strong></p>
					<p class="tnum">EWMA ({adc.ewma_span_days}-day span) <strong>{fmtNum(adc.ewma, 2)}</strong></p>
					<p class="tnum">Trend {c.forecast.trend_per_day !== null ? `${fmtNum(c.forecast.trend_per_day, 3)}/day` : '—'} <span class="text-ink-2">{c.forecast.trend_applied ? '(applied)' : '(not applied)'}</span></p>
				</div>
				<p class="formula mt-2">{adc.weighted_ma_formula}</p>
				<p class="mt-1.5">Production forecast: <strong class="tnum">{fmtNum(c.forecast.daily_demand, 2)} {unit}/day</strong>{c.forecast.override ? ' (manual override)' : ''}</p>
			</li>
			<li class="rounded border border-line bg-panel p-3">
				<p class="font-semibold">3 · Days of stock cover</p>
				<p class="formula mt-1.5">{c.days_of_stock_cover.formula}</p>
				<p class="mt-1.5 tnum">{fmtInt(c.usable_stock.value)} ÷ {fmtNum(c.forecast.daily_demand, 2)} = <strong>{fmtNum(c.days_of_stock_cover.value, 2)} days</strong></p>
			</li>
			<li class="rounded border border-line bg-panel p-3">
				<p class="font-semibold">4 · Day-by-day projection</p>
				<p class="mt-1 text-ink-2">{c.projection.description}</p>
				{#if c.projection.inbound.length}
					<p class="mt-1.5">Confirmed inbound:</p>
					<ul class="mt-1 list-inside list-disc text-ink-2">
						{#each c.projection.inbound as inbound, i (i)}
							<li class="tnum">{fmtInt(inbound.quantity)} on {fmtDate(inbound.date)} · {inbound.source}{inbound.reference ? ` ${inbound.reference}` : ''}</li>
						{/each}
					</ul>
				{:else}
					<p class="mt-1.5 text-ink-2">No confirmed inbound supply within the horizon.</p>
				{/if}
				<p class="mt-1.5 tnum">
					First day with unmet demand: <strong>{c.projection.stockout_date ? fmtDate(c.projection.stockout_date) : `none within ${c.projection.horizon_days} days`}</strong> ·
					unmet demand next 30 days <strong>{fmtNum(c.projection.unmet_demand_30d, 1)}</strong> · expiry wastage next 30 days
					<strong>{fmtNum(c.projection.expiry_wastage_30d, 1)}</strong>
				</p>
			</li>
			<li class="rounded border border-line bg-panel p-3">
				<p class="font-semibold">5 · Risk classification</p>
				<p class="formula mt-1.5">{c.risk_rule}</p>
				<p class="mt-1.5">Result: <strong>{detail.risk_level}</strong></p>
			</li>
			<li class="rounded border border-line bg-panel p-3">
				<p class="font-semibold">6 · Confidence · {c.confidence.level} (score {fmtNum(c.confidence.score, 2)})</p>
				<p class="mt-1 text-ink-2">Derived from data quality and backtest error{c.backtest_wape !== null ? ` (WAPE ${fmtPct(c.backtest_wape)})` : ''}, never from the model's own opinion.</p>
				<ul class="mt-1.5 space-y-0.5">
					{#each c.confidence.factors as factor (factor.factor)}
						<li class="tnum">{factor.impact < 0 ? '−' : '±'}{fmtNum(Math.abs(factor.impact), 2)} · {factor.detail}</li>
					{/each}
				</ul>
			</li>
		</ol>
	</section>

	<section class="grid gap-4 md:grid-cols-2">
		<div class="rounded border border-line bg-panel p-3 text-sm">
			<h3 class="panel-title mb-2">Data quality</h3>
			<dl class="grid grid-cols-2 gap-y-1">
				<dt class="text-ink-2">Days observed</dt>
				<dd class="tnum">{detail.data_quality.observed_days} of {detail.data_quality.lookback_days}</dd>
				<dt class="text-ink-2">Missing, last 30 days</dt>
				<dd class="tnum">{detail.data_quality.missing_days_30}</dd>
				<dt class="text-ink-2">Last record</dt>
				<dd>{fmtDate(detail.data_quality.last_observed_date)}</dd>
				<dt class="text-ink-2">Volatility (CV)</dt>
				<dd class="tnum">{fmtNum(detail.data_quality.volatility_cv, 2)}</dd>
			</dl>
			{#if detail.data_quality.flags.length}
				<ul class="mt-2 space-y-1 border-t border-line pt-2">
					{#each detail.data_quality.flags as flag (flag.code + flag.message)}
						<li class="text-ink-2"><strong class="text-ink">{flagLabel(flag.code)}:</strong> {flag.message}</li>
					{/each}
				</ul>
			{/if}
		</div>
		<div class="rounded border border-line bg-panel p-3 text-sm">
			<h3 class="panel-title mb-2">Risk history</h3>
			{#if detail.history.length}
				<table class="table">
					<thead><tr><th scope="col">Run</th><th scope="col">Trigger</th><th scope="col">Risk</th><th scope="col" class="num">Stock-out in</th></tr></thead>
					<tbody>
						{#each detail.history.slice(0, 8) as h (h.run_id)}
							<tr>
								<td class="tnum">#{h.run_id} <span class="block text-xs text-ink-2">{fmtDateTime(h.created_at)}</span></td>
								<td class="max-w-[10rem] truncate text-xs text-ink-2" title={h.trigger}>{h.trigger}</td>
								<td><RiskBadge level={h.risk_level} size="sm" /></td>
								<td class="num">{fmtDays(h.days_until_stockout)}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			{:else}
				<p class="text-ink-2">Only one forecast run so far.</p>
			{/if}
		</div>
	</section>

	<div class="flex flex-wrap gap-2">
		{#if detail.series_id}
			<a class="btn btn-sm" href="/inventory/{detail.series_id}"><ArrowUpRight size={13} /> Batches & ledger</a>
		{/if}
		<a class="btn btn-sm" href="/decisions?facility={detail.facility_id}&medicine={detail.medicine_id}"><Sparkles size={13} /> Decision brief</a>
		<a class="btn btn-sm" href="/simulator?facility={detail.facility_id}&medicine={detail.medicine_id}"><FlaskConical size={13} /> Simulate options</a>
	</div>
</div>
