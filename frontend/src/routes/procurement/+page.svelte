<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { ArrowRight, Play, TriangleExclamationPoint } from '@lucide/svelte';
	import { api } from '$lib/api/client';
	import { getFacilities } from '$lib/api/lookups';
	import { Resource } from '$lib/api/resource.svelte';
	import type { FacilitySummary, Page, ProcurementRow, PurchaseOrder, RecommendationRun } from '$lib/api/types';
	import EmptyState from '$lib/components/EmptyState.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Pagination from '$lib/components/Pagination.svelte';
	import Segmented from '$lib/components/Segmented.svelte';
	import SelectField from '$lib/components/SelectField.svelte';
	import SimulatedTag from '$lib/components/SimulatedTag.svelte';
	import StatusBadge from '$lib/components/StatusBadge.svelte';
	import { fmtCompact, fmtDate, fmtInt, fmtValue } from '$lib/format';
	import { PERMISSIONS, session } from '$lib/session.svelte';
	import { notify } from '$lib/toast';

	interface RunSummary {
		recommendations?: number;
		by_priority?: Record<string, number>;
		total_units?: number;
		estimated_value?: number;
		units_coverable_by_redistribution?: number;
	}

	const LIMIT = 25;
	const orderParam = $derived(Number(page.url.searchParams.get('order')) || null);
	const view = $derived(page.url.searchParams.get('view') ?? (orderParam ? 'orders' : 'recommendations'));
	function setParams(update: (params: URLSearchParams) => void) {
		const params = new URLSearchParams(page.url.searchParams);
		update(params);
		goto(`?${params}`, { replaceState: true, noScroll: true, keepFocus: true });
	}
	const setView = (value: string) =>
		setParams((p) => {
			p.set('view', value);
			p.delete('order');
		});

	let facilities = $state<FacilitySummary[]>([]);
	$effect(() => {
		getFacilities().then((list) => (facilities = list)).catch(() => {});
	});
	const facilityItems = $derived([{ value: '', label: 'All facilities' }, ...facilities.map((f) => ({ value: String(f.id), label: f.name }))]);

	// --- Engine run -------------------------------------------------------------------------------
	const latest = new Resource(() => api.get<RecommendationRun | null>('/procurement/latest-run'));
	$effect(() => {
		void session.revision;
		void latest.load();
	});
	const summary = $derived((latest.data?.summary ?? {}) as RunSummary);
	let running = $state(false);
	async function runEngine() {
		running = true;
		try {
			const result = await api.post<{ run: RecommendationRun }>('/procurement/run');
			const s = result.run.summary as RunSummary;
			notify.success(
				`Procurement run #${result.run.id} complete`,
				`${fmtInt(s.recommendations ?? 0)} recommended order(s). Open transfer recommendations were netted off before sizing each order.`
			);
			session.touch();
		} catch (error) {
			notify.error('Procurement run failed', error);
		} finally {
			running = false;
		}
	}

	// --- Recommended orders -----------------------------------------------------------------------
	let priority = $state('');
	let facility = $state('');
	let offset = $state(0);
	const recs = new Resource(() =>
		api.get<Page<ProcurementRow> & { as_of: string }>('/procurement/recommendations', {
			status: 'OPEN',
			priority: priority || undefined,
			facility_id: facility || undefined,
			limit: LIMIT,
			offset
		})
	);
	$effect(() => {
		void session.revision;
		if (view === 'recommendations') void recs.load();
	});

	// --- Purchase orders --------------------------------------------------------------------------
	let orderStatus = $state('OPEN');
	let orderOffset = $state(0);
	const orderStatuses = $derived(orderStatus === 'OPEN' ? ['SUBMITTED', 'CONFIRMED'] : orderStatus === 'ALL' ? [] : [orderStatus]);
	const orders = new Resource(() =>
		api.get<Page<PurchaseOrder>>('/procurement/orders', { status: orderStatuses, facility_id: facility || undefined, limit: LIMIT, offset: orderOffset })
	);
	// A deep link (?order=ID) targets one order, whatever its status or position in the list.
	const linked = new Resource(() => (orderParam ? api.get<PurchaseOrder>(`/procurement/orders/${orderParam}`) : Promise.resolve(undefined)));
	$effect(() => {
		void session.revision;
		if (view === 'orders') {
			void orders.load();
			void linked.load();
		}
	});

	const priorityItems = [
		{ value: '', label: 'All priorities' },
		{ value: 'CRITICAL', label: 'Critical' },
		{ value: 'HIGH', label: 'High' },
		{ value: 'MEDIUM', label: 'Medium' }
	];
	const priorityTone: Record<string, string> = {
		CRITICAL: 'var(--color-risk-critical-wash)',
		HIGH: 'var(--color-risk-high-wash)',
		MEDIUM: 'var(--color-risk-medium-wash)',
		LOW: 'var(--color-risk-low-wash)'
	};
</script>

<svelte:head><title>Procurement · MedFlux</title></svelte:head>

<PageHeader
	eyebrow="Act · Intelligent procurement"
	title="Procurement planning"
	description="What the network still has to buy once transfers are counted. Open transfer recommendations are netted off first, so stock that already exists in the network is not bought twice."
>
	{#snippet actions()}
		<SimulatedTag />
		{#if session.can(PERMISSIONS.PROCUREMENT_RUN)}
			<button type="button" class="btn btn-primary" onclick={runEngine} disabled={running}><Play size={14} /> {running ? 'Running…' : 'Run procurement engine'}</button>
		{/if}
	{/snippet}
</PageHeader>

<section class="panel mb-5" class:refreshing={latest.refreshing}>
	{#if latest.initialLoading}
		<Loading compact />
	{:else if latest.error && latest.data === undefined}
		<div class="p-4"><ErrorState message={latest.error} retry={() => latest.load()} /></div>
	{:else if !latest.data}
		<EmptyState compact title="The procurement engine has not run yet" body="Run it to size an order for every series whose inventory position is below its target stock." />
	{:else}
		<div class="grid gap-px bg-line sm:grid-cols-2 lg:grid-cols-5">
			{#each [
				{ label: 'Recommended orders', value: fmtInt(summary.recommendations ?? 0), sub: `Run #${latest.data.id} · as of ${fmtDate(latest.data.as_of_date)}` },
				{ label: 'Critical · High', value: `${summary.by_priority?.CRITICAL ?? 0} · ${summary.by_priority?.HIGH ?? 0}`, sub: 'Stock-out expected before delivery could arrive' },
				{ label: 'Units to buy (gross)', value: fmtCompact(summary.total_units ?? 0), sub: `Est. value ${fmtValue(summary.estimated_value ?? 0)}` },
				{ label: 'Coverable by transfers', value: fmtCompact(summary.units_coverable_by_redistribution ?? 0), sub: 'Units open transfer recommendations could supply' },
				{ label: 'Open purchase orders', value: '→', sub: 'Counted as inbound supply by every forecast', href: '?view=orders' }
			] as tile (tile.label)}
				<svelte:element this={tile.href ? 'a' : 'div'} href={tile.href} class="bg-panel px-4 py-3 {tile.href ? 'hover:bg-white' : ''}">
					<p class="text-xs font-semibold text-ink-2">{tile.label}</p>
					<p class="mt-1 text-xl leading-none font-semibold tnum">{tile.value}</p>
					<p class="mt-1.5 text-xs text-ink-2">{tile.sub}</p>
				</svelte:element>
			{/each}
		</div>
	{/if}
</section>

<div class="mb-4 flex flex-wrap items-center gap-3">
	<Segmented
		label="Procurement view"
		value={view}
		onchange={setView}
		items={[
			{ value: 'recommendations', label: 'Recommended orders', count: view === 'recommendations' ? (recs.data?.total ?? null) : null },
			{ value: 'orders', label: 'Purchase orders', count: view === 'orders' ? (orders.data?.total ?? null) : null }
		]}
	/>
	<SelectField class="w-60" ariaLabel="Facility" items={facilityItems} bind:value={facility} onchange={() => ((offset = 0), (orderOffset = 0))} />
	{#if view === 'recommendations'}
		<SelectField class="w-44" ariaLabel="Priority" items={priorityItems} bind:value={priority} onchange={() => (offset = 0)} />
	{:else}
		<Segmented
			label="Order status"
			value={orderStatus}
			onchange={(v) => ((orderStatus = v), (orderOffset = 0))}
			items={[
				{ value: 'OPEN', label: 'Open' },
				{ value: 'RECEIVED', label: 'Received' },
				{ value: 'CANCELLED', label: 'Cancelled' },
				{ value: 'ALL', label: 'All' }
			]}
		/>
	{/if}
</div>

{#if view === 'recommendations'}
	<section class="panel" class:refreshing={recs.refreshing}>
		{#if recs.initialLoading}
			<Loading />
		{:else if recs.error && !recs.data}
			<div class="p-4"><ErrorState message={recs.error} retry={() => recs.load()} /></div>
		{:else if recs.data && recs.data.items.length === 0}
			<EmptyState title="No open order recommendations" body="Every series has enough stock, confirmed inbound supply or an approved transfer to cover its target. Run the engine to refresh.">
				<a href="/redistribution" class="btn btn-sm">Redistribution <ArrowRight size={13} /></a>
			</EmptyState>
		{:else if recs.data}
			<div class="table-wrap">
				<table class="table">
					<thead>
						<tr>
							<th scope="col">Priority</th>
							<th scope="col">Medicine · Facility</th>
							<th scope="col" class="num" title="Order quantity before any transfer is counted">Gross need</th>
							<th scope="col" class="num" title="Units open transfer recommendations could supply instead">Transfer offset</th>
							<th scope="col" class="num" title="Left to buy if those transfers are approved">Net order</th>
							<th scope="col">Supplier · lead time</th>
							<th scope="col">Order by</th>
							<th scope="col" class="num">Est. value</th>
						</tr>
					</thead>
					<tbody>
						{#each recs.data.items as r (r.id)}
							<tr class="row-link" onclick={() => goto(`/procurement/${r.id}`)} onkeydown={(e) => e.key === 'Enter' && goto(`/procurement/${r.id}`)} tabindex="0">
								<td>
									<span class="inline-flex h-[1.375rem] items-center rounded-[3px] border border-black/5 px-1.5 text-xs font-semibold" style:background={priorityTone[r.priority]}>
										{r.priority.charAt(0) + r.priority.slice(1).toLowerCase()}
									</span>
								</td>
								<td>
									<a href="/procurement/{r.id}" class="font-semibold hover:underline">{r.medicine.name}</a>
									<p class="text-xs text-ink-2">{r.facility.name}</p>
								</td>
								<td class="num">{fmtInt(r.gross_need)}</td>
								<td class="num {r.transfer_offset ? '' : 'muted'}">{r.transfer_offset ? `− ${fmtInt(r.transfer_offset)}` : '—'}</td>
								<td class="num font-semibold">{fmtInt(r.net_order)}</td>
								<td>
									<p>{r.supplier?.name ?? '—'}</p>
									<p class="text-xs text-ink-2">{r.lead_time_days ?? '—'} day lead time</p>
								</td>
								<td>
									{#if r.order_by_date}
										<p class="tnum">{fmtDate(r.order_by_date)}</p>
										{#if r.days_short > 0}
											<p class="flex items-center gap-1 text-xs text-risk-critical-ink"><TriangleExclamationPoint size={12} /> Arrives {r.days_short} d after stock-out</p>
										{:else}
											<p class="text-xs text-ink-2">Latest to arrive in time</p>
										{/if}
									{:else}
										<p class="text-xs text-ink-2">No stock-out projected</p>
									{/if}
								</td>
								<td class="num">{fmtValue(r.estimated_value)}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
			<Pagination total={recs.data.total} limit={LIMIT} offset={offset} onchange={(o) => (offset = o)} />
		{/if}
	</section>
	<p class="mt-2 text-xs text-ink-2">
		Gross need is the order the engine sizes before transfers. Net order is what remains if the offsetting transfers are approved. Values are notional simulated cost units.
	</p>
{:else}
	{#if orderParam}
		<section class="panel mb-4">
			{#if linked.initialLoading}
				<Loading compact />
			{:else if linked.error && !linked.data}
				<div class="p-4"><ErrorState message={linked.error} retry={() => linked.load()} title="Could not load this purchase order" /></div>
			{:else if linked.data}
				{@const o = linked.data}
				<header class="panel-head">
					<div>
						<h2 class="panel-title">{o.po_number}</h2>
						<p class="panel-sub mt-0.5">{o.facility.name} · {o.supplier?.name ?? 'No supplier'} · ordered {fmtDate(o.order_date)} · expected {fmtDate(o.expected_date)}{o.overdue ? ' (overdue)' : ''}</p>
					</div>
					<div class="flex items-center gap-2">
						<StatusBadge status={o.status} />
						{#if o.recommendation_id}<a class="btn btn-sm" href="/procurement/{o.recommendation_id}">Source recommendation</a>{/if}
						<button type="button" class="btn btn-ghost btn-sm" onclick={() => setParams((p) => p.delete('order'))}>Close</button>
					</div>
				</header>
				<div class="table-wrap">
					<table class="table">
						<thead><tr><th scope="col">Medicine</th><th scope="col" class="num">Ordered</th><th scope="col" class="num">Received</th><th scope="col" class="num">Unit cost</th></tr></thead>
						<tbody>
							{#each o.items as item (item.id)}
								<tr>
									<td>{item.medicine_name}</td>
									<td class="num font-semibold">{fmtInt(item.quantity)} {item.unit}</td>
									<td class="num">{fmtInt(item.received_quantity)}</td>
									<td class="num">{fmtValue(item.unit_cost)}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
				{#if o.notes}<p class="border-t border-line px-4 py-2 text-sm"><span class="text-ink-2">Notes:</span> {o.notes}</p>{/if}
			{/if}
		</section>
	{/if}
	<section class="panel" class:refreshing={orders.refreshing}>
		{#if orders.initialLoading}
			<Loading />
		{:else if orders.error && !orders.data}
			<div class="p-4"><ErrorState message={orders.error} retry={() => orders.load()} /></div>
		{:else if orders.data && orders.data.items.length === 0}
			<EmptyState title="No purchase orders" body="Orders raised from a recommendation appear here, and open ones count as inbound supply in every forecast." />
		{:else if orders.data}
			<div class="table-wrap">
				<table class="table">
					<thead>
						<tr><th scope="col">Order</th><th scope="col">Facility</th><th scope="col">Supplier</th><th scope="col">Status</th><th scope="col" class="num">Ordered</th><th scope="col" class="num">Expected</th><th scope="col" class="num">Value</th></tr>
					</thead>
					<tbody>
						{#each orders.data.items as o (o.id)}
							<tr class="row-link" class:row-active={o.id === orderParam} onclick={() => setParams((p) => (p.set('view', 'orders'), p.set('order', String(o.id))))}>
								<td><span class="font-semibold">{o.po_number}</span></td>
								<td>{o.facility.name}</td>
								<td class="muted">{o.supplier?.name ?? "—"}</td>
								<td><StatusBadge status={o.status} />{#if o.overdue}<span class="ml-1 text-xs text-risk-critical-ink">overdue</span>{/if}</td>
								<td class="num">{fmtDate(o.order_date)}</td>
								<td class="num">{fmtDate(o.expected_date)}</td>
								<td class="num">{fmtValue(o.total_value)}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
			<Pagination total={orders.data.total} limit={LIMIT} offset={orderOffset} onchange={(o) => (orderOffset = o)} />
		{/if}
	</section>
{/if}
