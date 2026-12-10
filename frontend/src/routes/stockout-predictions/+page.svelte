<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { Search } from '@lucide/svelte';
	import { api } from '$lib/api/client';
	import { getFacilities } from '$lib/api/lookups';
	import { Resource } from '$lib/api/resource.svelte';
	import type { FacilitySummary, SeriesPage, StockoutDetail } from '$lib/api/types';
	import ConfidenceBadge from '$lib/components/ConfidenceBadge.svelte';
	import EmptyState from '$lib/components/EmptyState.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import FlagChips from '$lib/components/FlagChips.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import Modal from '$lib/components/Modal.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Pagination from '$lib/components/Pagination.svelte';
	import RiskBadge from '$lib/components/RiskBadge.svelte';
	import Segmented from '$lib/components/Segmented.svelte';
	import SelectField from '$lib/components/SelectField.svelte';
	import SeriesInsight from '$lib/components/SeriesInsight.svelte';
	import { fmtDate, fmtDays, fmtInt, fmtNum } from '$lib/format';
	import { session } from '$lib/session.svelte';

	const LIMIT = 50;
	let riskFilter = $state('ATRISK');
	let facilityId = $state('');
	let confidence = $state('');
	let sort = $state('risk');
	let query = $state('');
	let debounced = $state('');
	let offset = $state(0);
	let facilities = $state<FacilitySummary[]>([]);

	$effect(() => {
		getFacilities().then((list) => (facilities = list)).catch(() => {});
	});

	$effect(() => {
		const value = query;
		if (value.trim() === debounced) return;
		const timer = setTimeout(() => {
			debounced = value.trim();
			offset = 0;
		}, 250);
		return () => clearTimeout(timer);
	});

	const risks = $derived(riskFilter === 'ATRISK' ? ['CRITICAL', 'HIGH'] : riskFilter === 'ALL' ? [] : [riskFilter]);
	const list = new Resource(() =>
		api.get<SeriesPage>('/stockout-risks', {
			risk: risks,
			facility_id: facilityId || undefined,
			confidence: confidence || undefined,
			q: debounced || undefined,
			sort,
			limit: LIMIT,
			offset
		})
	);

	$effect(() => {
		void session.revision;
		void list.load();
	});

	const snapshotId = $derived(Number(page.url.searchParams.get('snapshot')) || null);
	let drawerOpen = $state(false);
	const detail = new Resource(() => (snapshotId ? api.get<StockoutDetail>(`/stockout-risks/${snapshotId}`) : Promise.resolve(undefined)));
	$effect(() => {
		if (snapshotId) {
			drawerOpen = true;
			void detail.load();
		}
	});

	function open(id: number) {
		goto(`?snapshot=${id}`, { replaceState: true, noScroll: true, keepFocus: true });
	}
	function closed() {
		goto(page.url.pathname, { replaceState: true, noScroll: true, keepFocus: true });
	}

	const counts = $derived(list.data?.risk_counts);
</script>

<svelte:head><title>Stock-out predictions · MedFlux</title></svelte:head>

<PageHeader
	eyebrow="Module A · predictive stock-out"
	title="Stock-out predictions"
	description="Every facility × medicine series projected day by day from usable stock, confirmed inbound supply, batch expiry and forecast demand. Open a row to see the full calculation."
/>

<div class="mb-4 flex flex-wrap items-end gap-3">
	<Segmented
		label="Risk level"
		bind:value={riskFilter}
		onchange={() => (offset = 0)}
		items={[
			{ value: 'ATRISK', label: 'Critical + high', count: counts ? counts.CRITICAL + counts.HIGH : null },
			{ value: 'CRITICAL', label: 'Critical', count: counts?.CRITICAL },
			{ value: 'HIGH', label: 'High', count: counts?.HIGH },
			{ value: 'MEDIUM', label: 'Medium', count: counts?.MEDIUM },
			{ value: 'LOW', label: 'Low', count: counts?.LOW },
			{ value: 'ALL', label: 'All' }
		]}
	/>
	<SelectField
		class="w-56"
		label="Facility"
		bind:value={facilityId}
		onchange={() => (offset = 0)}
		items={[{ value: '', label: 'All facilities' }, ...facilities.map((f) => ({ value: String(f.id), label: f.name }))]}
	/>
	<SelectField
		class="w-44"
		label="Confidence"
		bind:value={confidence}
		onchange={() => (offset = 0)}
		items={[
			{ value: '', label: 'Any confidence' },
			{ value: 'HIGH', label: 'High' },
			{ value: 'MEDIUM', label: 'Medium' },
			{ value: 'LOW', label: 'Low' }
		]}
	/>
	<SelectField
		class="w-44"
		label="Sort by"
		bind:value={sort}
		items={[
			{ value: 'risk', label: 'Risk, then urgency' },
			{ value: 'days', label: 'Days to stock-out' },
			{ value: 'cover', label: 'Days of cover' },
			{ value: 'facility', label: 'Facility' },
			{ value: 'medicine', label: 'Medicine' }
		]}
	/>
	<div class="field w-56">
		<label class="label" for="q">Medicine or facility</label>
		<div class="relative">
			<Search size={14} class="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-ink-3" />
			<input id="q" class="input pl-8" type="search" placeholder="Search" bind:value={query} />
		</div>
	</div>
</div>

<section class="panel">
	{#if list.initialLoading}
		<Loading />
	{:else if list.error && !list.data}
		<div class="p-4"><ErrorState message={list.error} retry={() => list.load()} /></div>
	{:else if list.data}
		{#if list.data.items.length === 0}
			<EmptyState title="No series match these filters" body="Try a different risk level or clear the search." />
		{:else}
			<div class="table-wrap" class:refreshing={list.refreshing}>
				<table class="table">
					<thead>
						<tr>
							<th scope="col">Medicine</th>
							<th scope="col">Facility</th>
							<th scope="col">Risk</th>
							<th scope="col" class="num">Stock-out</th>
							<th scope="col" class="num">Cover</th>
							<th scope="col" class="num">Usable</th>
							<th scope="col" class="num">Safety stock</th>
							<th scope="col" class="num">Demand/day</th>
							<th scope="col">Confidence</th>
							<th scope="col">Signals</th>
						</tr>
					</thead>
					<tbody>
						{#each list.data.items as row (row.snapshot_id)}
							<tr class="row-link" class:row-active={row.snapshot_id === snapshotId} onclick={() => open(row.snapshot_id)}>
								<td>
									<button type="button" class="text-left font-semibold hover:underline" onclick={(e) => { e.stopPropagation(); open(row.snapshot_id); }}>
										{row.medicine_name}
									</button>
									<span class="block text-xs text-ink-2">{row.unit}{row.is_essential ? ' · essential' : ''}</span>
								</td>
								<td class="muted">{row.facility_name}</td>
								<td><RiskBadge level={row.risk_level} /></td>
								<td class="num">
									{fmtDays(row.days_until_stockout)}
									{#if row.projected_stockout_date}<span class="block text-xs text-ink-2">{fmtDate(row.projected_stockout_date)}</span>{/if}
								</td>
								<td class="num">{fmtNum(row.days_of_cover, 1)} d</td>
								<td class="num">
									{fmtInt(row.usable_stock)}
									{#if row.below_safety_stock}<span class="block text-[0.6875rem] font-semibold text-risk-high-ink">below safety</span>{/if}
								</td>
								<td class="num muted">{fmtInt(row.safety_stock)}</td>
								<td class="num">{fmtNum(row.forecast_daily_demand, 2)}</td>
								<td><ConfidenceBadge level={row.confidence} showLabel={false} /></td>
								<td><FlagChips flags={row.flag_codes} /></td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
			<Pagination total={list.data.total} limit={LIMIT} offset={offset} onchange={(o) => (offset = o)} />
		{/if}
		<p class="border-t border-line px-4 py-2 text-xs text-ink-2">
			Forecast run #{list.data.forecast_run_id} as of {fmtDate(list.data.as_of)} · simulated data.
		</p>
	{/if}
</section>

<Modal
	bind:open={drawerOpen}
	drawer
	title={detail.data ? `${detail.data.medicine_name}` : 'Stock-out prediction'}
	description={detail.data ? `${detail.data.facility_name} · ${detail.data.unit}` : undefined}
	onclose={closed}
>
	{#if detail.data && detail.data.snapshot_id === snapshotId}
		<SeriesInsight detail={detail.data} compact />
	{:else if detail.error}
		<ErrorState message={detail.error} retry={() => detail.load()} />
	{:else}
		<Loading />
	{/if}
</Modal>
