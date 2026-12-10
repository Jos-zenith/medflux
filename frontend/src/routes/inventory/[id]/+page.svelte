<script lang="ts">
	import { page } from '$app/state';
	import { Tabs } from '@ark-ui/svelte/tabs';
	import { ArrowLeft, ArrowRight, Lock, PackagePlus, Pill, SlidersHorizontal, Undo2 } from '@lucide/svelte';
	import { api } from '$lib/api/client';
	import { Resource } from '$lib/api/resource.svelte';
	import type { Reservation, SeriesDetail, SeriesRow } from '$lib/api/types';
	import ConsumptionChart from '$lib/charts/ConsumptionChart.svelte';
	import EmptyState from '$lib/components/EmptyState.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import ReasonDialog from '$lib/components/ReasonDialog.svelte';
	import RiskBadge from '$lib/components/RiskBadge.svelte';
	import SeriesInsight from '$lib/components/SeriesInsight.svelte';
	import StatusBadge from '$lib/components/StatusBadge.svelte';
	import StockActionDialog, { type StockAction } from '$lib/components/StockActionDialog.svelte';
	import { fmtDate, fmtDateTime, fmtDays, fmtInt, fmtNum, sentenceCase } from '$lib/format';
	import { PERMISSIONS, session } from '$lib/session.svelte';
	import { notify } from '$lib/toast';

	const id = $derived(Number(page.params.id));
	const detail = new Resource(() => api.get<SeriesDetail>(`/inventory/series/${id}`));
	$effect(() => {
		void id;
		void session.revision;
		void detail.load();
	});

	let tab = $state('forecast');
	let actionOpen = $state(false);
	let action = $state<StockAction>('consumption');
	let loop = $state<{ before?: SeriesRow | null; after?: SeriesRow | null; action: StockAction } | null>(null);
	let releasing = $state<Reservation | null>(null);
	let releaseOpen = $state(false);

	function startAction(kind: StockAction) {
		action = kind;
		actionOpen = true;
	}

	function done(result: { before?: SeriesRow | null; after?: SeriesRow | null; action: StockAction }) {
		loop = result.before || result.after ? result : null;
		session.touch();
	}

	async function release(reason: string) {
		if (!releasing) return;
		try {
			await api.post(`/inventory/reservations/${releasing.id}/release`, { reason });
			notify.success('Reservation released', `${fmtInt(releasing.quantity)} units returned to usable stock.`);
			session.touch();
		} catch (error) {
			notify.error('Could not release reservation', error);
			throw error;
		}
	}

	const canDispense = $derived(detail.data ? session.canWriteFor(PERMISSIONS.CONSUMPTION_WRITE, detail.data.snapshot.facility_id) : false);
	const canWrite = $derived(detail.data ? session.canWriteFor(PERMISSIONS.INVENTORY_WRITE, detail.data.snapshot.facility_id) : false);
</script>

<svelte:head><title>{detail.data ? `${detail.data.snapshot.medicine_name} · ${detail.data.snapshot.facility_code}` : 'Series'} · MedFlux</title></svelte:head>

<a href="/inventory" class="mb-3 inline-flex items-center gap-1 text-xs font-semibold text-ink-2 hover:text-ink"><ArrowLeft size={13} /> Inventory</a>

{#if detail.initialLoading}
	<Loading />
{:else if detail.error && !detail.data}
	<ErrorState message={detail.error} retry={() => detail.load()} />
{:else if detail.data}
	{@const d = detail.data}
	{@const s = d.snapshot}
	<PageHeader eyebrow="{s.facility_name} · {s.facility_code}" title={s.medicine_name} description="Unit: {s.unit} · supplier {d.policy.supplier_name ?? 'not set'} · {d.policy.lead_time_days}-day lead time · review every {d.policy.review_period_days} days">
		{#snippet actions()}
			{#if canDispense}
				<button type="button" class="btn" onclick={() => startAction('consumption')}><Pill size={14} /> Record dispensing</button>
			{/if}
			{#if canWrite}
				<button type="button" class="btn" onclick={() => startAction('receipt')}><PackagePlus size={14} /> Receive</button>
				<button type="button" class="btn" onclick={() => startAction('adjustment')}><SlidersHorizontal size={14} /> Adjust</button>
				<button type="button" class="btn" onclick={() => startAction('reservation')}><Lock size={14} /> Reserve</button>
			{/if}
		{/snippet}
	</PageHeader>

	{#if !canDispense && !canWrite}
		<p class="mb-4 text-xs text-ink-2">
			Read-only for your role{session.user?.facility_name ? ` (writes limited to ${session.user.facility_name})` : ''}.
		</p>
	{/if}

	{#if loop?.after}
		<section class="panel mb-5 border-sage-500" aria-live="polite">
			<header class="panel-head bg-sage-50">
				<h2 class="panel-title">Closed loop · recalculated after your {loop.action === 'consumption' ? 'dispensing record' : 'stock movement'}</h2>
				<button type="button" class="btn btn-ghost btn-sm" onclick={() => (loop = null)}>Dismiss</button>
			</header>
			<div class="grid gap-px bg-line sm:grid-cols-4">
				{#each [
					{ label: 'Risk', before: loop.before?.risk_level, after: loop.after.risk_level, badge: true },
					{ label: 'Usable stock', before: fmtInt(loop.before?.usable_stock), after: fmtInt(loop.after.usable_stock) },
					{ label: 'Forecast demand / day', before: fmtNum(loop.before?.forecast_daily_demand, 2), after: fmtNum(loop.after.forecast_daily_demand, 2) },
					{ label: 'Stock-out in', before: loop.before ? fmtDays(loop.before.days_until_stockout) : '—', after: fmtDays(loop.after.days_until_stockout) }
				] as item (item.label)}
					<div class="bg-panel px-4 py-3">
						<p class="text-xs text-ink-2">{item.label}</p>
						<p class="mt-1 flex items-center gap-2 text-sm">
							{#if item.badge}
								{#if item.before}<RiskBadge level={item.before} size="sm" />{:else}—{/if}
								<ArrowRight size={13} class="text-ink-3" />
								<RiskBadge level={String(item.after)} size="sm" />
							{:else}
								<span class="text-ink-2 tnum">{item.before}</span>
								<ArrowRight size={13} class="text-ink-3" />
								<strong class="tnum">{item.after}</strong>
							{/if}
						</p>
					</div>
				{/each}
			</div>
			{#if loop.after.flag_codes.length}
				<p class="border-t border-line px-4 py-2 text-xs text-ink-2">Data-quality signals now: {loop.after.flag_codes.join(', ')}</p>
			{/if}
		</section>
	{/if}

	<div class:refreshing={detail.refreshing}>
		<Tabs.Root bind:value={tab} lazyMount>
			<Tabs.List class="tab-list mb-4">
				<Tabs.Trigger value="forecast" class="tab-trigger">Forecast & risk</Tabs.Trigger>
				<Tabs.Trigger value="batches" class="tab-trigger">Batches <span class="tab-count">{d.batches.length}</span></Tabs.Trigger>
				<Tabs.Trigger value="ledger" class="tab-trigger">Ledger <span class="tab-count">{d.movements.length}</span></Tabs.Trigger>
				<Tabs.Trigger value="reservations" class="tab-trigger">Reservations <span class="tab-count">{d.reservations.filter((r) => r.status === 'ACTIVE').length}</span></Tabs.Trigger>
				<Tabs.Trigger value="supply" class="tab-trigger">Inbound & transfers <span class="tab-count">{d.open_orders.length + d.transfers.length}</span></Tabs.Trigger>
				<Tabs.Trigger value="consumption" class="tab-trigger">Consumption history</Tabs.Trigger>
			</Tabs.List>

			<Tabs.Content value="forecast"><SeriesInsight detail={{ ...s, series_id: d.series_id }} /></Tabs.Content>

			<Tabs.Content value="batches">
				<section class="panel">
					<p class="border-b border-line bg-sunken/60 px-4 py-2 text-xs text-ink-2">Ordered First-Expiry-First-Out: dispensing always draws from the top batch first.</p>
					{#if d.batches.length === 0}
						<EmptyState compact title="No batches on hand" />
					{:else}
						<div class="table-wrap">
							<table class="table">
								<thead><tr><th scope="col">FEFO</th><th scope="col">Batch</th><th scope="col" class="num">Expiry</th><th scope="col">Status</th><th scope="col" class="num">On hand</th><th scope="col" class="num">Reserved</th><th scope="col" class="num">Usable</th><th scope="col" class="num">Unit cost</th><th scope="col">Received</th></tr></thead>
								<tbody>
									{#each d.batches as b, i (b.id)}
										<tr>
											<td class="tnum text-ink-2">{i + 1}</td>
											<td class="code">{b.batch_no}{#if b.source_batch_id}<span class="block text-[0.6875rem]">via transfer</span>{/if}</td>
											<td class="num">{fmtDate(b.expiry_date)}<span class="block text-xs text-ink-2">{b.days_to_expiry} d</span></td>
											<td><RiskBadge level={b.expiry_status} /></td>
											<td class="num">{fmtInt(b.quantity)}</td>
											<td class="num muted">{b.reserved ? fmtInt(b.reserved) : '—'}</td>
											<td class="num font-semibold">{fmtInt(b.usable)}</td>
											<td class="num muted">{fmtNum(b.unit_cost, 2)}</td>
											<td class="text-xs text-ink-2">{fmtDate(b.received_date)} · {b.storage_location}</td>
										</tr>
									{/each}
								</tbody>
							</table>
						</div>
					{/if}
				</section>
			</Tabs.Content>

			<Tabs.Content value="ledger">
				<section class="panel">
					<p class="border-b border-line bg-sunken/60 px-4 py-2 text-xs text-ink-2">Append-only: every change is a new signed entry; balances are reproducible from this list.</p>
					<div class="table-wrap max-h-[560px] overflow-y-auto">
						<table class="table">
							<thead><tr><th scope="col">Business date</th><th scope="col">Type</th><th scope="col">Batch</th><th scope="col" class="num">Change</th><th scope="col" class="num">Balance</th><th scope="col">Reason</th><th scope="col">By · recorded</th></tr></thead>
							<tbody>
								{#each d.movements as m (m.id)}
									<tr>
										<td class="whitespace-nowrap">{fmtDate(m.business_date)}</td>
										<td><span class="chip">{sentenceCase(m.movement_type)}</span></td>
										<td class="code">{m.batch_no}</td>
										<td class="num font-semibold">{m.quantity > 0 ? '+' : '−'}{fmtInt(Math.abs(m.quantity))}</td>
										<td class="num">{fmtInt(m.balance_after)}</td>
										<td class="max-w-xs text-xs text-ink-2">{m.reason}{#if m.reference_type === 'transfer_proposal'} · <a class="link" href="/redistribution/{m.reference_id}">transfer</a>{/if}</td>
										<td class="text-xs text-ink-2">{m.performed_by_name ?? 'System'} · {fmtDateTime(m.occurred_at)}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				</section>
			</Tabs.Content>

			<Tabs.Content value="reservations">
				<section class="panel">
					{#if d.reservations.length === 0}
						<EmptyState compact title="No reservations" body="Clinical reservations and approved-transfer commitments appear here." />
					{:else}
						<div class="table-wrap">
							<table class="table">
								<thead><tr><th scope="col">Kind</th><th scope="col">Batch</th><th scope="col" class="num">Quantity</th><th scope="col">Status</th><th scope="col">Reason</th><th scope="col">Created</th><th scope="col"></th></tr></thead>
								<tbody>
									{#each d.reservations as r (r.id)}
										<tr>
											<td>{r.kind === 'CLINICAL_ALLOCATION' ? 'Clinical allocation' : 'Transfer commitment'}</td>
											<td class="code">{r.batch_no}</td>
											<td class="num">{fmtInt(r.quantity)}</td>
											<td><StatusBadge status={r.status} /></td>
											<td class="text-xs text-ink-2">{r.reason}</td>
											<td class="text-xs text-ink-2">{fmtDateTime(r.created_at)}</td>
											<td class="text-right">
												{#if canWrite && r.status === 'ACTIVE' && r.kind === 'CLINICAL_ALLOCATION'}
													<button type="button" class="btn btn-ghost btn-sm" onclick={() => { releasing = r; releaseOpen = true; }}><Undo2 size={13} /> Release</button>
												{/if}
											</td>
										</tr>
									{/each}
								</tbody>
							</table>
						</div>
					{/if}
				</section>
			</Tabs.Content>

			<Tabs.Content value="supply">
				<div class="grid gap-5 lg:grid-cols-2">
					<section class="panel">
						<header class="panel-head"><h2 class="panel-title">Open purchase orders</h2></header>
						{#if d.open_orders.length === 0}
							<EmptyState compact title="No open orders" />
						{:else}
							<ul class="divide-y divide-line">
								{#each d.open_orders as po (po.id)}
									<li class="flex items-center justify-between px-4 py-2.5">
										<div>
											<a class="font-semibold hover:underline" href="/procurement?order={po.id}">{po.po_number}</a>
											<p class="text-xs text-ink-2">{po.items.map((i) => `${fmtInt(i.quantity)} ${i.unit}`).join(', ')} · expected {fmtDate(po.expected_date)}{po.overdue ? ' · overdue' : ''}</p>
										</div>
										<StatusBadge status={po.status} />
									</li>
								{/each}
							</ul>
						{/if}
					</section>
					<section class="panel">
						<header class="panel-head"><h2 class="panel-title">Transfers</h2></header>
						{#if d.transfers.length === 0}
							<EmptyState compact title="No transfers for this medicine here" />
						{:else}
							<ul class="divide-y divide-line">
								{#each d.transfers as t (t.id)}
									<li class="flex items-center justify-between px-4 py-2.5">
										<div>
											<a class="font-semibold hover:underline" href="/redistribution/{t.id}">{t.proposal_no}</a>
											<p class="text-xs text-ink-2">{fmtInt(t.quantity)} {t.medicine.unit} · {t.source_facility.name} → {t.destination_facility.name}</p>
										</div>
										<StatusBadge status={t.status} />
									</li>
								{/each}
							</ul>
						{/if}
					</section>
				</div>
			</Tabs.Content>

			<Tabs.Content value="consumption">
				<ConsumptionChart points={d.consumption} forecast={s.forecast_daily_demand} unit={s.unit} title="Daily consumption, last 90 days" height={260} />
			</Tabs.Content>
		</Tabs.Root>
	</div>

	<StockActionDialog
		bind:open={actionOpen}
		{action}
		facilityId={s.facility_id}
		medicineId={s.medicine_id}
		unit={s.unit}
		batches={d.batches}
		simulationDate={d.as_of}
		ondone={done}
	/>
	<ReasonDialog
		bind:open={releaseOpen}
		title="Release reservation"
		description={releasing ? `${fmtInt(releasing.quantity)} units on batch ${releasing.batch_no} return to usable stock.` : undefined}
		confirmLabel="Release"
		onconfirm={release}
	/>
{/if}
