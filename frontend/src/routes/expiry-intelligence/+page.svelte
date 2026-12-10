<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { ArrowLeftRight, Building, CircleCheck, CircleX } from '@lucide/svelte';
	import { api } from '$lib/api/client';
	import { getFacilities } from '$lib/api/lookups';
	import { Resource } from '$lib/api/resource.svelte';
	import type { ExpiryAssessment, ExpiryBatchDetail, ExpiryOverview, ExpiryRecipient, ExpiryStatus, FacilitySummary, Page } from '$lib/api/types';
	import ChartFrame from '$lib/charts/ChartFrame.svelte';
	import EChart from '$lib/charts/EChart.svelte';
	import { SERIES, barSeries, baseGrid, categoryAxis, escapeHtml, itemTooltip, tooltipHtml, valueAxis } from '$lib/charts/theme';
	import EmptyState from '$lib/components/EmptyState.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import Modal from '$lib/components/Modal.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Pagination from '$lib/components/Pagination.svelte';
	import ProposeTransferDialog from '$lib/components/ProposeTransferDialog.svelte';
	import RiskBadge from '$lib/components/RiskBadge.svelte';
	import Segmented from '$lib/components/Segmented.svelte';
	import SelectField from '$lib/components/SelectField.svelte';
	import { fmtDate, fmtInt, fmtNum, fmtValue } from '$lib/format';
	import { PERMISSIONS, session } from '$lib/session.svelte';

	type BatchPage = Page<ExpiryAssessment> & { as_of: string; thresholds: ExpiryOverview['thresholds'] };

	const LIMIT = 50;
	const STATUSES: ExpiryStatus[] = ['EXPIRED', 'CRITICAL', 'HIGH', 'MEDIUM'];
	let statusFilter = $state('ATRISK');
	let facilityId = $state(page.url.searchParams.get('facility') ?? '');
	let offset = $state(0);
	let facilities = $state<FacilitySummary[]>([]);

	$effect(() => {
		getFacilities().then((list) => (facilities = list)).catch(() => {});
	});

	const overview = new Resource(() => api.get<ExpiryOverview>('/expiry/overview'));
	const statuses = $derived(statusFilter === 'ATRISK' ? ['CRITICAL', 'HIGH', 'MEDIUM'] : statusFilter === 'ALL' ? [] : [statusFilter]);
	const list = new Resource(() =>
		api.get<BatchPage>('/expiry/batches', {
			status: statuses,
			facility_id: facilityId || undefined,
			include_normal: statusFilter === 'ALL',
			limit: LIMIT,
			offset
		})
	);

	$effect(() => {
		void session.revision;
		void overview.load();
	});
	$effect(() => {
		void session.revision;
		void list.load();
	});

	const batchId = $derived(Number(page.url.searchParams.get('batch')) || null);
	let drawerOpen = $state(false);
	const detail = new Resource(() => (batchId ? api.get<ExpiryBatchDetail>(`/expiry/batches/${batchId}`) : Promise.resolve(undefined)));
	$effect(() => {
		void session.revision;
		if (batchId) {
			drawerOpen = true;
			void detail.load();
		}
	});

	function openBatch(id: number) {
		const params = new URLSearchParams(page.url.searchParams);
		params.set('batch', String(id));
		goto(`?${params}`, { replaceState: true, noScroll: true, keepFocus: true });
	}
	function closed() {
		const params = new URLSearchParams(page.url.searchParams);
		params.delete('batch');
		goto(params.size ? `?${params}` : page.url.pathname, { replaceState: true, noScroll: true, keepFocus: true });
	}

	const facilityRows = $derived(
		(overview.data?.by_facility ?? []).filter((f) => f.potential_wastage_units > 0).sort((a, b) => b.potential_wastage_units - a.potential_wastage_units)
	);
	const chartOption = $derived({
		grid: baseGrid({ right: 24 }),
		xAxis: valueAxis(),
		yAxis: categoryAxis(facilityRows.map((f) => f.facility_name), { inverse: true }),
		tooltip: itemTooltip((p: { dataIndex: number }) => {
			const f = facilityRows[p.dataIndex];
			return tooltipHtml(escapeHtml(f.facility_name), [
				{ label: 'Potential wastage', value: `${fmtInt(f.potential_wastage_units)} units`, color: SERIES[0] },
				{ label: 'Batches at risk', value: fmtInt(f.batches_at_risk) },
				{ label: 'Value at risk', value: fmtValue(f.value_at_risk) }
			]);
		}),
		series: [barSeries('Potential wastage', facilityRows.map((f) => Math.round(f.potential_wastage_units)), SERIES[0], true)]
	});

	const canPropose = $derived(session.can(PERMISSIONS.TRANSFER_CREATE));
	let proposeOpen = $state(false);
	let target = $state<ExpiryRecipient | null>(null);
	function propose(recipient: ExpiryRecipient) {
		target = recipient;
		proposeOpen = true;
	}
	const statusLabel: Record<string, string> = { EXPIRED: 'Expired', CRITICAL: 'Critical', HIGH: 'High', MEDIUM: 'Medium', NORMAL: 'Normal' };
</script>

<svelte:head><title>Expiry intelligence · MedFlux</title></svelte:head>

<PageHeader
	eyebrow="Module B · batch-level expiry"
	title="Expiry intelligence"
	description="Each batch is matched against forecast demand First-Expiry-First-Out. Units the facility cannot use before the batch expires are potential wastage — and candidates for redistribution."
/>

{#if overview.initialLoading}
	<Loading />
{:else if overview.error && !overview.data}
	<ErrorState message={overview.error} retry={() => overview.load()} />
{:else if overview.data}
	{@const o = overview.data}
	<div class="mb-5 grid gap-5 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]" class:refreshing={overview.refreshing}>
		<section class="panel">
			<header class="panel-head">
				<div>
					<h2 class="panel-title">Exposure by expiry window</h2>
					<p class="panel-sub mt-0.5">
						Windows: critical ≤ {o.thresholds.critical_max_days} d · high ≤ {o.thresholds.high_max_days} d · medium ≤ {o.thresholds.medium_max_days} d
					</p>
				</div>
			</header>
			<div class="table-wrap">
				<table class="table">
					<thead><tr><th scope="col">Window</th><th scope="col" class="num">Batches</th><th scope="col" class="num">Units on hand</th><th scope="col" class="num">Potential wastage</th><th scope="col" class="num">Value at risk</th></tr></thead>
					<tbody>
						{#each STATUSES as s (s)}
							{@const b = o.by_status[s]}
							<tr
								class="row-link"
								class:row-active={statusFilter === s}
								onclick={() => {
									statusFilter = s;
									offset = 0;
								}}
							>
								<td><RiskBadge level={s} /></td>
								<td class="num">{fmtInt(b?.batches ?? 0)}</td>
								<td class="num">{fmtInt(b?.units ?? 0)}</td>
								<td class="num font-semibold">{fmtInt(b?.potential_wastage_units ?? 0)}</td>
								<td class="num">{fmtValue(b?.value_at_risk ?? 0)}</td>
							</tr>
						{/each}
					</tbody>
					<tfoot>
						<tr class="border-t border-line-strong">
							<td class="font-semibold">Near expiry + expired</td>
							<td class="num font-semibold">{fmtInt(o.near_expiry_batches + o.expired_batches)}</td>
							<td class="num font-semibold">{fmtInt(o.units_approaching_expiry)}</td>
							<td class="num font-semibold">{fmtInt(o.potential_wastage_units)}</td>
							<td class="num font-semibold">{fmtValue(o.potential_wastage_value)}</td>
						</tr>
					</tfoot>
				</table>
			</div>
			<p class="border-t border-line px-4 py-2 text-xs text-ink-2">
				{fmtInt(o.total_batches)} batches assessed · forecast run #{o.forecast_run_id} as of {fmtDate(o.as_of)} · value in notional units (no currency modelled).
			</p>
		</section>

		<ChartFrame
			title="Potential wastage by facility"
			subtitle="Units not expected to be used before expiry · click a bar to filter"
			columns={[
				{ key: 'facility_name', label: 'Facility' },
				{ key: 'batches_at_risk', label: 'Batches at risk', numeric: true },
				{ key: 'potential_wastage_units', label: 'Potential wastage', numeric: true, format: (v) => fmtInt(v as number) },
				{ key: 'value_at_risk', label: 'Value at risk', numeric: true, format: (v) => fmtValue(v as number) }
			]}
			rows={facilityRows}
		>
			{#if facilityRows.length}
				<EChart
					option={chartOption}
					height={Math.max(160, facilityRows.length * 38 + 30)}
					label="Potential wastage units by facility"
					onselect={(p) => {
						facilityId = String(facilityRows[p.dataIndex].facility_id);
						offset = 0;
					}}
				/>
			{:else}
				<EmptyState compact title="No projected wastage" body="Every batch is expected to be used before it expires." />
			{/if}
		</ChartFrame>
	</div>
{/if}

<div class="mb-4 flex flex-wrap items-end gap-3">
	<Segmented
		label="Expiry window"
		bind:value={statusFilter}
		onchange={() => (offset = 0)}
		items={[
			{ value: 'ATRISK', label: 'Near expiry' },
			{ value: 'CRITICAL', label: 'Critical', count: overview.data?.by_status.CRITICAL?.batches },
			{ value: 'HIGH', label: 'High', count: overview.data?.by_status.HIGH?.batches },
			{ value: 'MEDIUM', label: 'Medium', count: overview.data?.by_status.MEDIUM?.batches },
			{ value: 'EXPIRED', label: 'Expired', count: overview.data?.by_status.EXPIRED?.batches },
			{ value: 'ALL', label: 'All batches' }
		]}
	/>
	<SelectField
		class="w-60"
		label="Facility"
		bind:value={facilityId}
		onchange={() => (offset = 0)}
		items={[{ value: '', label: 'All facilities' }, ...facilities.map((f) => ({ value: String(f.id), label: f.name }))]}
	/>
</div>

<section class="panel">
	{#if list.initialLoading}
		<Loading />
	{:else if list.error && !list.data}
		<div class="p-4"><ErrorState message={list.error} retry={() => list.load()} /></div>
	{:else if list.data}
		{#if list.data.items.length === 0}
			<EmptyState title="No batches in this window" body="Choose another expiry window or facility." />
		{:else}
			<div class="table-wrap" class:refreshing={list.refreshing}>
				<table class="table">
					<thead>
						<tr>
							<th scope="col">Batch</th>
							<th scope="col">Medicine</th>
							<th scope="col">Facility</th>
							<th scope="col" class="num">Expires</th>
							<th scope="col">Window</th>
							<th scope="col" class="num">On hand</th>
							<th scope="col" class="num">Used before expiry</th>
							<th scope="col" class="num">Potential wastage</th>
							<th scope="col" class="num">Value at risk</th>
						</tr>
					</thead>
					<tbody>
						{#each list.data.items as row (row.batch_id)}
							<tr class="row-link" class:row-active={row.batch_id === batchId} onclick={() => openBatch(row.batch_id)}>
								<td>
									<button type="button" class="code font-semibold hover:underline" onclick={(e) => { e.stopPropagation(); openBatch(row.batch_id); }}>{row.batch_no}</button>
									<span class="block text-xs text-ink-2">FEFO #{row.fefo_rank}</span>
								</td>
								<td>{row.medicine_name}<span class="block text-xs text-ink-2">{row.unit}</span></td>
								<td class="muted">{row.facility_name}</td>
								<td class="num whitespace-nowrap">{fmtDate(row.expiry_date)}<span class="block text-xs text-ink-2">{row.days_to_expiry < 0 ? `${-row.days_to_expiry} d ago` : `in ${row.days_to_expiry} d`}</span></td>
								<td><RiskBadge level={row.status} /></td>
								<td class="num">{fmtInt(row.quantity)}</td>
								<td class="num muted">{fmtInt(row.expected_consumption)}</td>
								<td class="num font-semibold">{fmtInt(row.potential_surplus)}</td>
								<td class="num">{fmtValue(row.value_at_risk)}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
			<Pagination total={list.data.total} limit={LIMIT} {offset} onchange={(o) => (offset = o)} />
		{/if}
	{/if}
</section>

<Modal
	bind:open={drawerOpen}
	drawer
	size="lg"
	title={detail.data ? `Batch ${detail.data.assessment.batch_no}` : 'Batch expiry analysis'}
	description={detail.data ? `${detail.data.medicine_name} · ${detail.data.facility_name}` : undefined}
	onclose={closed}
>
	{#if detail.data && detail.data.assessment.batch_id === batchId}
		{@const d = detail.data}
		{@const a = d.assessment}
		<div class="space-y-5">
			<div class="flex flex-wrap items-center gap-2">
				<RiskBadge level={a.status} label="{statusLabel[a.status]} · {a.days_to_expiry < 0 ? 'expired' : `${a.days_to_expiry} days to expiry`}" />
				<a class="btn btn-sm ml-auto" href="/facilities/{a.facility_id}"><Building size={13} /> Facility</a>
			</div>
			<dl class="grid grid-cols-2 gap-px overflow-hidden rounded border border-line bg-line sm:grid-cols-4">
				{#each [
					{ label: 'On hand', value: fmtInt(a.quantity), sub: d.unit },
					{ label: 'Expected use before expiry', value: fmtInt(a.expected_consumption), sub: `${fmtNum(a.daily_demand, 2)} / day forecast` },
					{ label: 'Potential wastage', value: fmtInt(a.potential_surplus), sub: 'on hand − expected use' },
					{ label: 'Value at risk', value: fmtValue(a.value_at_risk), sub: `${fmtNum(a.unit_cost, 2)} per unit` }
				] as item (item.label)}
					<div class="bg-panel px-3 py-2.5">
						<dt class="text-xs text-ink-2">{item.label}</dt>
						<dd class="mt-0.5 text-lg leading-tight font-semibold">{item.value}</dd>
						<dd class="text-xs text-ink-2">{item.sub}</dd>
					</div>
				{/each}
			</dl>

			<section>
				<h3 class="panel-title mb-2">How the wastage was calculated</h3>
				<p class="text-sm text-ink-2">{d.method_note}</p>
				<p class="formula mt-2">potential wastage = max(0, quantity − FEFO-allocated demand before expiry)</p>
				<p class="mt-1.5 text-sm tnum">
					{fmtInt(a.quantity)} − {fmtNum(a.expected_consumption, 1)} = <strong>{fmtNum(a.potential_surplus, 1)}</strong>
					{#if a.reserved_clinical || a.committed_transfer}<span class="text-ink-2"> · {fmtInt(a.reserved_clinical)} reserved, {fmtInt(a.committed_transfer)} committed to transfers</span>{/if}
				</p>
			</section>

			<section>
				<h3 class="panel-title mb-2">Batches of this medicine at {d.facility_name} (FEFO order)</h3>
				<div class="table-wrap rounded border border-line">
					<table class="table">
						<thead><tr><th scope="col">FEFO</th><th scope="col">Batch</th><th scope="col" class="num">Expires</th><th scope="col">Window</th><th scope="col" class="num">On hand</th><th scope="col" class="num">Expected use</th><th scope="col" class="num">Wastage</th></tr></thead>
						<tbody>
							{#each d.siblings as s (s.batch_id)}
								<tr class:row-active={s.batch_id === a.batch_id}>
									<td class="tnum">{s.fefo_rank}</td>
									<td class="code">{s.batch_no}</td>
									<td class="num">{fmtDate(s.expiry_date)}</td>
									<td><RiskBadge level={s.status} size="sm" /></td>
									<td class="num">{fmtInt(s.quantity)}</td>
									<td class="num muted">{fmtInt(s.expected_consumption)}</td>
									<td class="num font-semibold">{fmtInt(s.potential_surplus)}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			</section>

			<section>
				<h3 class="panel-title mb-1">Where this stock could be used in time</h3>
				<p class="mb-2 text-xs text-ink-2">
					Each facility is checked for need, transit time, remaining shelf life after the handling buffer and cold chain. Absorbable quantity = what the recipient would use before expiry.
				</p>
				{#if d.eligible_recipients.length === 0}
					<EmptyState compact title="No other facility stocks this medicine" />
				{:else}
					<ul class="divide-y divide-line rounded border border-line bg-panel">
						{#each d.eligible_recipients as r (r.facility_id)}
							<li class="flex flex-wrap items-start gap-3 px-3 py-2.5">
								{#if r.feasible}
									<CircleCheck size={16} class="mt-0.5 shrink-0 text-risk-low" aria-label="Feasible" />
								{:else}
									<CircleX size={16} class="mt-0.5 shrink-0 text-ink-3" aria-label="Not feasible" />
								{/if}
								<div class="min-w-0 flex-1">
									<p class="font-semibold">{r.facility_name} <span class="text-xs font-normal text-ink-2">{r.feasible ? 'feasible' : 'not feasible'}</span></p>
									{#if r.feasible}
										<p class="text-xs text-ink-2 tnum">
											Can use {fmtInt(r.absorbable_quantity)} before expiry · {r.transit_days} d transit · transport {fmtValue(r.transport_cost)} · avoids {fmtInt(r.wastage_avoided_units)} units of wastage
										</p>
									{:else}
										<p class="text-xs text-ink-2">{r.reasons.join(' · ')}</p>
									{/if}
								</div>
								{#if r.feasible && canPropose && a.status !== 'EXPIRED'}
									<button type="button" class="btn btn-sm" onclick={() => propose(r)}><ArrowLeftRight size={13} /> Propose {fmtInt(r.proposed_quantity)}</button>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}
				{#if !canPropose}
					<p class="mt-2 text-xs text-ink-2">Your role can review these options; a supply coordinator creates the proposal.</p>
				{/if}
			</section>
		</div>

		{#if target}
			<ProposeTransferDialog
				bind:open={proposeOpen}
				source={{ id: a.facility_id, name: d.facility_name }}
				destination={{ id: target.facility_id, name: target.facility_name }}
				medicine={{ id: a.medicine_id, name: d.medicine_name, unit: d.unit }}
				suggestedQuantity={target.proposed_quantity}
				maxQuantity={target.absorbable_quantity}
				mode="WASTAGE_PREVENTION"
				batchId={a.batch_id}
				context="Wastage prevention: batch {a.batch_no} expires {fmtDate(a.expiry_date)}; {fmtInt(a.potential_surplus)} units are not expected to be used at {d.facility_name}."
			/>
		{/if}
	{:else if detail.error}
		<ErrorState message={detail.error} retry={() => detail.load()} />
	{:else}
		<Loading />
	{/if}
</Modal>
