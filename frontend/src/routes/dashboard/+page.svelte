<script lang="ts">
	import { ArrowRight, ArrowUpRight, Play, RefreshCw } from '@lucide/svelte';
	import { goto } from '$app/navigation';
	import { api } from '$lib/api/client';
	import { Resource } from '$lib/api/resource.svelte';
	import type { BacktestSummary, DashboardData, Page, Recommendation, StockoutDetail } from '$lib/api/types';
	import NetworkMap from '$lib/charts/NetworkMap.svelte';
	import RiskBar from '$lib/charts/RiskBar.svelte';
	import TrajectoryChart from '$lib/charts/TrajectoryChart.svelte';
	import ConfidenceBadge from '$lib/components/ConfidenceBadge.svelte';
	import EmptyState from '$lib/components/EmptyState.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import RiskBadge from '$lib/components/RiskBadge.svelte';
	import SimulatedTag from '$lib/components/SimulatedTag.svelte';
	import Stat from '$lib/components/Stat.svelte';
	import { actionLabel, fmtCompact, fmtDate, fmtDateTime, fmtDays, fmtInt, fmtNum, fmtPct, fmtValue } from '$lib/format';
	import { PERMISSIONS, session } from '$lib/session.svelte';
	import { notify } from '$lib/toast';

	const dashboard = new Resource(() => api.get<DashboardData>('/analytics/dashboard'));
	const transferRecs = new Resource(() =>
		api.get<Page<Recommendation>>('/recommendations', { type: 'TRANSFER', status: 'OPEN', limit: 60 })
	);

	// Stored backtest of the latest forecast run: the evidence behind every accuracy number on this page.
	const backtest = new Resource(() => api.get<BacktestSummary>('/backtest/summary'));
	const detection = $derived(backtest.data?.stockout_detection);

	let selectedSnapshot = $state<number | null>(null);
	const focusId = $derived(selectedSnapshot ?? dashboard.data?.at_risk[0]?.snapshot_id ?? null);
	const focus = new Resource(() =>
		focusId ? api.get<StockoutDetail>(`/stockout-risks/${focusId}`) : Promise.resolve(undefined)
	);

	let running = $state(false);

	$effect(() => {
		void session.revision;
		void dashboard.load();
		void transferRecs.load();
		void backtest.load();
	});

	$effect(() => {
		void focusId;
		void focus.load();
	});

	const greeting = $derived.by(() => {
		const hour = new Date().getHours();
		return hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
	});

	async function runPipeline() {
		running = true;
		try {
			const result = await api.post<{
				redistribution_run: { summary: { recommendations: number } };
				procurement_run: { summary: { recommendations: number } } | null;
				procurement_skipped_reason: string | null;
			}>('/pipeline/run');
			notify.success(
				'Intelligence pipeline complete',
				`Forecasts refreshed · ${result.redistribution_run.summary.recommendations} transfer recommendation(s)` +
					(result.procurement_run ? ` · ${result.procurement_run.summary.recommendations} procurement recommendation(s)` : ' · procurement needs procurement:run')
			);
			session.touch();
		} catch (error) {
			notify.error('Pipeline failed', error);
		} finally {
			running = false;
		}
	}

	function activityHref(entity: string, id: string | null): string | null {
		if (!id) return null;
		if (entity === 'transfer_proposal') return `/redistribution/${id}`;
		if (entity === 'decision_brief') return `/decisions?brief=${id}`;
		if (entity === 'purchase_order') return `/procurement?order=${id}`;
		return null;
	}
</script>

<svelte:head><title>Dashboard · MedFlux</title></svelte:head>

{#if dashboard.initialLoading}
	<Loading label="Loading network intelligence…" />
{:else if dashboard.error && !dashboard.data}
	<ErrorState message={dashboard.error} retry={() => dashboard.load()} />
{:else if dashboard.data}
	{@const d = dashboard.data}
	{@const k = d.kpis}
	<PageHeader
		eyebrow="Network intelligence · as of {fmtDate(d.as_of)}"
		title="{greeting}, {session.user?.name ?? ''}"
		description="Your healthcare supply network at a glance: where stock will run out, where it will expire, and what to do about it."
	>
		{#snippet actions()}
			<button type="button" class="btn btn-ghost" onclick={() => session.touch()} disabled={dashboard.loading}>
				<RefreshCw size={14} class={dashboard.loading ? 'animate-spin' : ''} /> Refresh
			</button>
			{#if session.can(PERMISSIONS.INTELLIGENCE_RUN)}
				<button type="button" class="btn btn-primary" onclick={runPipeline} disabled={running}>
					<Play size={14} />
					{running ? 'Running pipeline…' : 'Run intelligence pipeline'}
				</button>
			{/if}
		{/snippet}
	</PageHeader>

	<div class:refreshing={dashboard.refreshing} class="space-y-5">
		<div class="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
			<Stat label="Facilities" value={fmtInt(k.facilities)} sub="{fmtInt(k.series)} stocked series" href="/facilities" />
			<Stat label="Medicines tracked" value={fmtInt(k.medicines)} sub="Essential-medicines formulary" href="/inventory" />
			<Stat
				label="Shortage alerts"
				value={fmtInt(k.risk_counts.CRITICAL + k.risk_counts.HIGH)}
				sub="{k.risk_counts.CRITICAL} critical · {k.risk_counts.HIGH} high"
				href="/stockout-predictions"
			/>
			<Stat label="Expiry alerts" value={fmtInt(k.near_expiry_batches)} sub="Batches expiring ≤ 60 days" href="/expiry-intelligence" />
			<Stat label="Expiry value at risk" value={fmtCompact(k.expiry_value_at_risk)} sub="{fmtCompact(k.expiry_units_at_risk)} units projected to expire unused" />
			<Stat
				label="Forecast error (WAPE)"
				value={fmtPct(k.forecast_wape, 1)}
				sub={detection?.precision != null && detection.recall != null
					? `Stock-out alerts ${fmtPct(detection.precision)} precise · ${fmtPct(detection.recall)} recall (simulated data)`
					: '14-day holdout backtest (simulated data)'}
				href="#accuracy"
			/>
		</div>

		<div class="grid gap-5 xl:grid-cols-[1.55fr_1fr]">
			<section class="panel">
				<header class="panel-head">
					<div>
						<h2 class="panel-title">Network risk overview</h2>
						<p class="panel-sub mt-0.5">{fmtInt(k.series)} facility × medicine series, by projected stock-out risk</p>
					</div>
					<a href="/stockout-predictions" class="link inline-flex items-center gap-1 text-xs">All predictions <ArrowRight size={12} /></a>
				</header>
				<div class="panel-body">
					<RiskBar counts={k.risk_counts} />
					<dl class="mt-4 grid grid-cols-3 gap-3 text-sm">
						<div class="well px-3 py-2">
							<dt class="text-xs text-ink-2">Below safety stock</dt>
							<dd class="mt-0.5 text-lg font-semibold">{fmtInt(k.below_safety_stock)}</dd>
						</div>
						<div class="well px-3 py-2">
							<dt class="text-xs text-ink-2">Unmet demand, next 30 days</dt>
							<dd class="mt-0.5 text-lg font-semibold">{fmtCompact(k.unmet_demand_30d_units)} <span class="text-xs font-normal text-ink-2">units</span></dd>
						</div>
						<div class="well px-3 py-2">
							<dt class="text-xs text-ink-2">Data-quality issues</dt>
							<dd class="mt-0.5 text-lg font-semibold">{fmtInt(k.series_with_quality_issues)} <span class="text-xs font-normal text-ink-2">series</span></dd>
						</div>
					</dl>
				</div>
				<div class="divider"></div>
				<header class="flex items-center justify-between px-4 pt-3 pb-2">
					<h3 class="panel-title">Priority list</h3>
					<span class="text-xs text-ink-2">Select a row to inspect its projection</span>
				</header>
				{#if d.at_risk.length === 0}
					<EmptyState compact title="No critical or high-risk series" body="Every series has more than a week of projected cover." />
				{:else}
					<div class="table-wrap max-h-[360px] overflow-y-auto">
						<table class="table">
							<thead>
								<tr>
									<th scope="col">Facility · Medicine</th>
									<th scope="col">Risk</th>
									<th scope="col" class="num">Stock-out in</th>
									<th scope="col" class="num">Usable</th>
									<th scope="col" class="num">Demand/day</th>
									<th scope="col">Confidence</th>
								</tr>
							</thead>
							<tbody>
								{#each d.at_risk as row (row.snapshot_id)}
									<tr
										class="row-link"
										class:row-active={row.snapshot_id === focusId}
										onclick={() => (selectedSnapshot = row.snapshot_id)}
										onkeydown={(e) => e.key === 'Enter' && (selectedSnapshot = row.snapshot_id)}
										tabindex="0"
									>
										<td>
											<p class="font-semibold">{row.medicine_name}</p>
											<p class="text-xs text-ink-2">{row.facility_name}{row.is_essential ? ' · essential' : ''}</p>
										</td>
										<td><RiskBadge level={row.risk_level} /></td>
										<td class="num">{fmtDays(row.days_until_stockout)}</td>
										<td class="num">{fmtInt(row.usable_stock)}</td>
										<td class="num">{fmtNum(row.forecast_daily_demand, 1)}</td>
										<td><ConfidenceBadge level={row.confidence} showLabel={false} /></td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				{/if}
			</section>

			<div class="space-y-5">
				<NetworkMap facilities={d.facilities} transfers={transferRecs.data?.items ?? []} />
				<section class="panel">
					<header class="panel-head">
						<h2 class="panel-title">Action pipeline</h2>
						<a href="/redistribution" class="link inline-flex items-center gap-1 text-xs">Redistribution <ArrowRight size={12} /></a>
					</header>
					<ol class="grid grid-cols-2 gap-px bg-line text-sm sm:grid-cols-4">
						<li class="bg-panel px-3 py-3">
							<p class="text-xs text-ink-2">Recommended</p>
							<p class="text-xl font-semibold">{k.open_transfer_recommendations.count}</p>
							<p class="text-xs text-ink-2">{fmtCompact(k.open_transfer_recommendations.units)} units</p>
						</li>
						<li class="bg-panel px-3 py-3">
							<p class="text-xs text-ink-2">Awaiting approval</p>
							<p class="text-xl font-semibold">{k.transfers_pending_approval}</p>
						</li>
						<li class="bg-panel px-3 py-3">
							<p class="text-xs text-ink-2">Approved · in transit</p>
							<p class="text-xl font-semibold">{k.transfers_in_transit}</p>
						</li>
						<li class="bg-panel px-3 py-3">
							<p class="text-xs text-ink-2">Completed</p>
							<p class="text-xl font-semibold">{k.transfers_completed}</p>
						</li>
					</ol>
					<div class="grid grid-cols-2 gap-px border-t border-line bg-line text-sm">
						<a href="/procurement" class="bg-panel px-3 py-3 hover:bg-white">
							<p class="text-xs text-ink-2">Open procurement recommendations</p>
							<p class="text-xl font-semibold">{k.open_procurement_recommendations.count}</p>
							<p class="text-xs text-ink-2">Est. value {fmtValue(k.open_procurement_recommendations.estimated_value)}</p>
						</a>
						<a href="/procurement" class="bg-panel px-3 py-3 hover:bg-white">
							<p class="text-xs text-ink-2">Open purchase orders</p>
							<p class="text-xl font-semibold">{k.open_purchase_orders.count}</p>
							<p class="text-xs text-ink-2">Value {fmtValue(k.open_purchase_orders.value)}</p>
						</a>
					</div>
				</section>
			</div>
		</div>

		<div class="grid gap-5 xl:grid-cols-[1.55fr_1fr]">
			<div>
				{#if focus.data}
					{@const f = focus.data}
					<TrajectoryChart
						title="Demand vs stock · {f.medicine_name} at {f.facility_name}"
						subtitle="Forecast {fmtNum(f.forecast_daily_demand, 2)} {f.unit}/day ({f.method}) against {fmtInt(f.usable_stock)} usable · {f.calculation.risk_rule}"
						trajectory={f.calculation.trajectory}
						safetyStock={f.safety_stock}
						unit={f.unit}
						stockoutDate={f.projected_stockout_date}
						dim={focus.loading}
					/>
					<div class="mt-2 flex justify-end">
						<a class="link inline-flex items-center gap-1 text-xs" href="/stockout-predictions?snapshot={f.snapshot_id}">
							Full calculation and evidence <ArrowUpRight size={12} />
						</a>
					</div>
				{:else if focus.loading}
					<div class="panel"><Loading label="Loading projection…" /></div>
				{:else if focus.error}
					<ErrorState message={focus.error} retry={() => focus.load()} />
				{/if}
			</div>

			<section class="panel">
				<header class="panel-head">
					<h2 class="panel-title">Decision activity</h2>
					<span class="text-xs text-ink-2">Forecast run #{d.forecast_run.id} · {d.forecast_run.trigger}</span>
				</header>
				{#if d.activity.length === 0}
					<EmptyState compact title="No activity yet" />
				{:else}
					<ol class="max-h-[330px] divide-y divide-line overflow-y-auto">
						{#each d.activity as item (item.id)}
							{@const href = activityHref(item.entity_type, item.entity_id)}
							<li class="flex items-start gap-3 px-4 py-2.5">
								<span class="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-sage-500"></span>
								<div class="min-w-0 flex-1">
									<p class="text-sm">
										{#if href}<a {href} class="font-semibold hover:underline">{actionLabel(item.action)}</a
											>{:else}<span class="font-semibold">{actionLabel(item.action)}</span>{/if}
										{#if item.details?.proposal_no}<span class="code ml-1">{item.details.proposal_no}</span>{/if}
										{#if item.details?.po_number}<span class="code ml-1">{item.details.po_number}</span>{/if}
									</p>
									<p class="text-xs text-ink-2">{item.user_name} · {fmtDateTime(item.created_at)}</p>
								</div>
							</li>
						{/each}
					</ol>
				{/if}
			</section>
		</div>

		<section class="panel scroll-mt-4" id="accuracy">
			<header class="panel-head">
				<div>
					<h2 class="panel-title">Forecast accuracy</h2>
					<p class="panel-sub mt-0.5">
						Scored on the last {backtest.data?.holdout_days ?? 14} days of consumption, held out from every method. These figures describe this simulated dataset; they are not a claim about real-world performance.
					</p>
				</div>
				<SimulatedTag />
			</header>
			{#if backtest.initialLoading}
				<Loading compact />
			{:else if backtest.error && !backtest.data}
				<div class="p-4"><ErrorState message={backtest.error} retry={() => backtest.load()} title="Could not load the backtest" /></div>
			{:else if backtest.data}
				{@const bt = backtest.data}
				{@const sd = bt.stockout_detection}
				<div class="grid gap-px bg-line sm:grid-cols-2 lg:grid-cols-4">
					<div class="bg-panel px-4 py-3">
						<p class="text-xs font-semibold text-ink-2">WAPE · {bt.production_method} (in production)</p>
						<p class="mt-1 text-xl leading-none font-semibold tnum">{fmtPct(bt.production?.wape, 1)}</p>
						<p class="mt-1.5 text-xs text-ink-2">Share of actual demand the forecast missed. Lower is better.</p>
					</div>
					<div class="bg-panel px-4 py-3">
						<p class="text-xs font-semibold text-ink-2">Bias</p>
						<p class="mt-1 text-xl leading-none font-semibold tnum">{bt.production?.bias != null && bt.production.bias > 0 ? '+' : ''}{fmtPct(bt.production?.bias, 1)}</p>
						<p class="mt-1.5 text-xs text-ink-2">Positive means the forecast runs high; near zero means it is not systematically off.</p>
					</div>
					<div class="bg-panel px-4 py-3">
						<p class="text-xs font-semibold text-ink-2">Stock-out alert precision</p>
						<p class="mt-1 text-xl leading-none font-semibold tnum">{fmtPct(sd.precision)}</p>
						<p class="mt-1.5 text-xs text-ink-2">{fmtInt(sd.true_positive)} of {fmtInt(sd.true_positive + sd.false_positive)} alerts were real stock-outs.</p>
					</div>
					<div class="bg-panel px-4 py-3">
						<p class="text-xs font-semibold text-ink-2">Stock-out recall</p>
						<p class="mt-1 text-xl leading-none font-semibold tnum">{fmtPct(sd.recall)}</p>
						<p class="mt-1.5 text-xs text-ink-2">{fmtInt(sd.true_positive)} of {fmtInt(sd.true_positive + sd.false_negative)} real stock-outs were flagged in advance.</p>
					</div>
				</div>
				<div class="table-wrap">
					<table class="table">
						<thead>
							<tr><th scope="col">Method</th><th scope="col" class="num">WAPE</th><th scope="col" class="num">MAE (units/day)</th><th scope="col" class="num">Bias</th><th scope="col" class="num">Series scored</th><th scope="col"></th></tr>
						</thead>
						<tbody>
							{#each bt.methods as m (m.method)}
								<tr>
									<td class="font-semibold">{m.method.replaceAll('_', ' ')}</td>
									<td class="num">{fmtPct(m.wape, 1)}</td>
									<td class="num">{fmtNum(m.mae, 2)}</td>
									<td class="num">{m.bias != null && m.bias > 0 ? '+' : ''}{fmtPct(m.bias, 1)}</td>
									<td class="num">{fmtInt(m.series_evaluated)}</td>
									<td>
										{#if m.method === bt.production_method}<span class="chip">In production</span>{/if}
										{#if m.method === bt.best_method_by_wape && m.method !== bt.production_method}<span class="chip">Best on this holdout</span>{/if}
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
				<p class="border-t border-line px-4 py-2.5 text-xs text-ink-2">
					{bt.basis} WAPE = {bt.definitions.WAPE}. Precision and recall ask: {bt.definitions.stockout_detection.charAt(0).toLowerCase() + bt.definitions.stockout_detection.slice(1)}
				</p>
			{/if}
		</section>

		<section class="panel">
			<header class="panel-head">
				<h2 class="panel-title">Facilities</h2>
				<a href="/facilities" class="link inline-flex items-center gap-1 text-xs">Facility directory <ArrowRight size={12} /></a>
			</header>
			<div class="table-wrap">
				<table class="table">
					<thead>
						<tr>
							<th scope="col">Facility</th>
							<th scope="col">Region</th>
							<th scope="col" class="num">Critical</th>
							<th scope="col" class="num">High</th>
							<th scope="col" class="num">Medium</th>
							<th scope="col" class="num">Below safety stock</th>
							<th scope="col" class="num">Expiry value at risk</th>
						</tr>
					</thead>
					<tbody>
						{#each d.facilities as f (f.facility_id)}
							<tr class="row-link" onclick={() => goto(`/facilities/${f.facility_id}`)}>
								<td><a href="/facilities/{f.facility_id}" class="font-semibold hover:underline">{f.facility_name}</a> <span class="code">{f.facility_code}</span></td>
								<td class="muted">{f.region}</td>
								<td class="num">{f.risk_counts.CRITICAL || '—'}</td>
								<td class="num">{f.risk_counts.HIGH || '—'}</td>
								<td class="num">{f.risk_counts.MEDIUM || '—'}</td>
								<td class="num">{f.below_safety_stock || '—'}</td>
								<td class="num">{f.expiry_value_at_risk ? fmtValue(f.expiry_value_at_risk) : '—'}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		</section>
	</div>
{/if}
