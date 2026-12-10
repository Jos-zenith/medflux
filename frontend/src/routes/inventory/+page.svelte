<script lang="ts">
	import { goto } from '$app/navigation';
	import { Search } from '@lucide/svelte';
	import { api } from '$lib/api/client';
	import { getFacilities, getMedicines } from '$lib/api/lookups';
	import { Resource } from '$lib/api/resource.svelte';
	import type { Batch, FacilitySummary, Medicine, Movement, Page, SeriesPage } from '$lib/api/types';
	import ComboField from '$lib/components/ComboField.svelte';
	import EmptyState from '$lib/components/EmptyState.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Pagination from '$lib/components/Pagination.svelte';
	import RiskBadge from '$lib/components/RiskBadge.svelte';
	import Segmented from '$lib/components/Segmented.svelte';
	import SelectField from '$lib/components/SelectField.svelte';
	import { fmtDate, fmtDateTime, fmtInt, fmtNum, sentenceCase } from '$lib/format';
	import { session } from '$lib/session.svelte';

	const LIMIT = 50;
	let view = $state('series');
	let facilityId = $state('');
	let medicineId = $state('');
	let belowSafety = $state(false);
	let expiryStatus = $state('');
	let movementType = $state('');
	let query = $state('');
	let debounced = $state('');
	let offset = $state(0);
	let facilities = $state<FacilitySummary[]>([]);
	let medicines = $state<Medicine[]>([]);

	$effect(() => {
		getFacilities().then((f) => (facilities = f)).catch(() => {});
		getMedicines().then((m) => (medicines = m)).catch(() => {});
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

	const series = new Resource(() =>
		api.get<SeriesPage>('/inventory/series', {
			facility_id: facilityId || undefined,
			medicine_id: medicineId || undefined,
			below_safety_stock: belowSafety || undefined,
			q: debounced || undefined,
			sort: 'facility',
			limit: LIMIT,
			offset
		})
	);
	const batches = new Resource(() =>
		api.get<Page<Batch>>('/inventory/batches', {
			facility_id: facilityId || undefined,
			medicine_id: medicineId || undefined,
			expiry_status: expiryStatus || undefined,
			q: debounced || undefined,
			limit: LIMIT,
			offset
		})
	);
	const ledger = new Resource(() =>
		api.get<Page<Movement>>('/inventory/movements', {
			facility_id: facilityId || undefined,
			medicine_id: medicineId || undefined,
			movement_type: movementType || undefined,
			limit: LIMIT,
			offset
		})
	);

	$effect(() => {
		void session.revision;
		if (view === 'series') void series.load();
		else if (view === 'batches') void batches.load();
		else void ledger.load();
	});

	function reset() {
		offset = 0;
	}
</script>

<svelte:head><title>Inventory · MedFlux</title></svelte:head>

<PageHeader
	eyebrow="Network"
	title="Medicine inventory"
	description="Stock positions, individual batches and the append-only stock ledger across all facilities. Quantities change only through recorded movements."
/>

<div class="mb-4 flex flex-wrap items-end gap-3">
	<Segmented
		label="View"
		bind:value={view}
		onchange={reset}
		items={[
			{ value: 'series', label: 'Stock positions' },
			{ value: 'batches', label: 'Batches' },
			{ value: 'ledger', label: 'Stock ledger' }
		]}
	/>
	<SelectField
		class="w-56"
		label="Facility"
		bind:value={facilityId}
		onchange={reset}
		items={[{ value: '', label: 'All facilities' }, ...facilities.map((f) => ({ value: String(f.id), label: f.name }))]}
	/>
	<ComboField
		class="w-72"
		label="Medicine"
		bind:value={medicineId}
		onchange={reset}
		placeholder="All medicines — type to search"
		items={medicines.map((m) => ({ value: String(m.id), label: m.display_name }))}
	/>
	{#if medicineId}
		<button type="button" class="btn btn-ghost btn-sm mb-1" onclick={() => { medicineId = ''; reset(); }}>Clear medicine</button>
	{/if}
	{#if view === 'series'}
		<label class="mb-2 flex items-center gap-2 text-sm"><input type="checkbox" class="check" bind:checked={belowSafety} onchange={reset} /> Below safety stock only</label>
	{:else if view === 'batches'}
		<SelectField
			class="w-44"
			label="Expiry status"
			bind:value={expiryStatus}
			onchange={reset}
			items={[
				{ value: '', label: 'Any status' },
				{ value: 'EXPIRED', label: 'Expired' },
				{ value: 'CRITICAL', label: 'Critical (≤ 7 d)' },
				{ value: 'HIGH', label: 'High (≤ 30 d)' },
				{ value: 'MEDIUM', label: 'Medium (≤ 60 d)' },
				{ value: 'NORMAL', label: 'Normal' }
			]}
		/>
	{:else}
		<SelectField
			class="w-48"
			label="Movement type"
			bind:value={movementType}
			onchange={reset}
			items={[
				{ value: '', label: 'All movements' },
				...['RECEIPT', 'CONSUMPTION', 'TRANSFER_OUT', 'TRANSFER_IN', 'ADJUSTMENT', 'EXPIRY_WRITE_OFF', 'OPENING_BALANCE'].map((t) => ({ value: t, label: sentenceCase(t) }))
			]}
		/>
	{/if}
	{#if view !== 'ledger'}
		<div class="field w-48">
			<label class="label" for="inv-q">Search</label>
			<div class="relative">
				<Search size={14} class="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-ink-3" />
				<input id="inv-q" class="input pl-8" type="search" placeholder={view === 'batches' ? 'Batch number' : 'Medicine'} bind:value={query} />
			</div>
		</div>
	{/if}
</div>

<section class="panel">
	{#if view === 'series'}
		{#if series.initialLoading}<Loading />
		{:else if series.error && !series.data}<div class="p-4"><ErrorState message={series.error} retry={() => series.load()} /></div>
		{:else if series.data}
			{#if series.data.items.length === 0}
				<EmptyState title="No stock positions match" />
			{:else}
				<div class="table-wrap" class:refreshing={series.refreshing}>
					<table class="table">
						<thead>
							<tr>
								<th scope="col">Medicine</th><th scope="col">Facility</th><th scope="col" class="num">Physical</th><th scope="col" class="num">Reserved</th><th scope="col" class="num">Usable</th>
								<th scope="col" class="num">Safety stock</th><th scope="col" class="num">Demand/day</th><th scope="col" class="num">Cover</th><th scope="col">Risk</th>
							</tr>
						</thead>
						<tbody>
							{#each series.data.items as row (row.snapshot_id)}
								<tr class="row-link" onclick={() => goto(`/inventory/${row.series_id}`)}>
									<td><a href="/inventory/{row.series_id}" class="font-semibold hover:underline">{row.medicine_name}</a><span class="block text-xs text-ink-2">{row.unit}</span></td>
									<td class="muted">{row.facility_name}</td>
									<td class="num">{fmtInt(row.physical_stock)}</td>
									<td class="num muted">{row.reserved_stock ? fmtInt(row.reserved_stock) : '—'}</td>
									<td class="num font-semibold">{fmtInt(row.usable_stock)}</td>
									<td class="num muted">{fmtInt(row.safety_stock)}{#if row.below_safety_stock}<span class="block text-[0.6875rem] font-semibold text-risk-high-ink">below</span>{/if}</td>
									<td class="num">{fmtNum(row.forecast_daily_demand, 2)}</td>
									<td class="num">{fmtNum(row.days_of_cover, 1)} d</td>
									<td><RiskBadge level={row.risk_level} /></td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
				<Pagination total={series.data.total} limit={LIMIT} {offset} onchange={(o) => (offset = o)} />
			{/if}
		{/if}
	{:else if view === 'batches'}
		{#if batches.initialLoading}<Loading />
		{:else if batches.error && !batches.data}<div class="p-4"><ErrorState message={batches.error} retry={() => batches.load()} /></div>
		{:else if batches.data}
			{#if batches.data.items.length === 0}
				<EmptyState title="No batches match" />
			{:else}
				<div class="table-wrap" class:refreshing={batches.refreshing}>
					<table class="table">
						<thead>
							<tr><th scope="col">Batch</th><th scope="col">Medicine</th><th scope="col">Facility</th><th scope="col" class="num">Expiry</th><th scope="col">Status</th><th scope="col" class="num">On hand</th><th scope="col" class="num">Reserved</th><th scope="col" class="num">Usable</th><th scope="col">Location</th></tr>
						</thead>
						<tbody>
							{#each batches.data.items as b (b.id)}
								<tr>
									<td class="code">{b.batch_no}</td>
									<td class="font-semibold">{b.medicine_name}</td>
									<td class="muted">{b.facility_name}</td>
									<td class="num">{fmtDate(b.expiry_date)}<span class="block text-xs text-ink-2">{b.days_to_expiry} d</span></td>
									<td><RiskBadge level={b.expiry_status} /></td>
									<td class="num">{fmtInt(b.quantity)}</td>
									<td class="num muted">{b.reserved ? fmtInt(b.reserved) : '—'}</td>
									<td class="num font-semibold">{fmtInt(b.usable)}</td>
									<td class="muted">{b.storage_location || '—'}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
				<Pagination total={batches.data.total} limit={LIMIT} {offset} onchange={(o) => (offset = o)} />
			{/if}
		{/if}
	{:else}
		{#if ledger.initialLoading}<Loading />
		{:else if ledger.error && !ledger.data}<div class="p-4"><ErrorState message={ledger.error} retry={() => ledger.load()} /></div>
		{:else if ledger.data}
			<p class="border-b border-line bg-sunken/60 px-4 py-2 text-xs text-ink-2">
				The ledger is append-only: the database rejects any update or deletion of a movement. Corrections are new, signed entries.
			</p>
			{#if ledger.data.items.length === 0}
				<EmptyState title="No movements match" />
			{:else}
				<div class="table-wrap" class:refreshing={ledger.refreshing}>
					<table class="table">
						<thead>
							<tr><th scope="col">Recorded</th><th scope="col">Type</th><th scope="col">Medicine · Batch</th><th scope="col">Facility</th><th scope="col" class="num">Change</th><th scope="col" class="num">Balance after</th><th scope="col">Reason · by</th></tr>
						</thead>
						<tbody>
							{#each ledger.data.items as m (m.id)}
								<tr>
									<td class="text-xs whitespace-nowrap">{fmtDate(m.business_date)}<span class="block text-ink-2">{fmtDateTime(m.occurred_at)}</span></td>
									<td><span class="chip">{sentenceCase(m.movement_type)}</span></td>
									<td><span class="font-semibold">{m.medicine_name}</span><span class="code block">{m.batch_no}</span></td>
									<td class="muted">{m.facility_name}</td>
									<td class="num font-semibold">{m.quantity > 0 ? '+' : '−'}{fmtInt(Math.abs(m.quantity))}</td>
									<td class="num">{fmtInt(m.balance_after)}</td>
									<td class="max-w-xs text-xs text-ink-2">{m.reason}{m.performed_by_name ? ` · ${m.performed_by_name}` : ''}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
				<Pagination total={ledger.data.total} limit={LIMIT} {offset} onchange={(o) => (offset = o)} />
			{/if}
		{/if}
	{/if}
</section>
