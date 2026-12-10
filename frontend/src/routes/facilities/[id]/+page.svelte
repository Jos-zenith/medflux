<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { ArrowLeft, Scale, Snowflake } from '@lucide/svelte';
	import { api } from '$lib/api/client';
	import { Resource } from '$lib/api/resource.svelte';
	import type { ExpiryAssessment, Facility, Proposal, PurchaseOrder, RiskCounts, SeriesRow } from '$lib/api/types';
	import RiskBar from '$lib/charts/RiskBar.svelte';
	import ConfidenceBadge from '$lib/components/ConfidenceBadge.svelte';
	import EmptyState from '$lib/components/EmptyState.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import FlagChips from '$lib/components/FlagChips.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import RiskBadge from '$lib/components/RiskBadge.svelte';
	import Segmented from '$lib/components/Segmented.svelte';
	import Stat from '$lib/components/Stat.svelte';
	import StatusBadge from '$lib/components/StatusBadge.svelte';
	import { fmtDate, fmtDays, fmtInt, fmtNum, fmtValue, sentenceCase } from '$lib/format';
	import { session } from '$lib/session.svelte';

	interface FacilityDetail {
		facility: Facility;
		as_of: string;
		forecast_run_id: number;
		risk_counts: RiskCounts;
		series: (SeriesRow & { series_id: number })[];
		expiry_at_risk: (ExpiryAssessment & { medicine_name: string; unit: string })[];
		expiry_value_at_risk: number;
		transfers: Proposal[];
		purchase_orders: PurchaseOrder[];
		staff: { id: number; name: string; role: string }[];
	}

	const id = $derived(Number(page.params.id));
	const detail = new Resource(() => api.get<FacilityDetail>(`/facilities/${id}`));
	$effect(() => {
		void id;
		void session.revision;
		void detail.load();
	});

	let tab = $state('risk');
	const shown = $derived(
		(detail.data?.series ?? []).filter((s) => (tab === 'risk' ? s.risk_level !== 'LOW' || s.below_safety_stock : true))
	);
</script>

<svelte:head><title>{detail.data?.facility.name ?? 'Facility'} · MedFlux</title></svelte:head>

<a href="/facilities" class="mb-3 inline-flex items-center gap-1 text-xs font-semibold text-ink-2 hover:text-ink"><ArrowLeft size={13} /> Facility directory</a>

{#if detail.initialLoading}
	<Loading />
{:else if detail.error && !detail.data}
	<ErrorState message={detail.error} retry={() => detail.load()} />
{:else if detail.data}
	{@const d = detail.data}
	<PageHeader eyebrow="{d.facility.code} · {sentenceCase(d.facility.type)} · {d.facility.region}" title={d.facility.name} description={d.facility.address}>
		{#snippet meta()}
			<div class="mt-2 flex flex-wrap gap-2">
				{#if d.facility.has_cold_chain}<span class="chip"><Snowflake size={11} /> Cold chain</span>{/if}
				{#if d.facility.legal_entity_name}
					<span class="chip" title="Stock moves routinely only between facilities under the same legal entity.">
						<Scale size={11} /> {d.facility.legal_entity_name}{d.facility.drug_licence_no ? ` · licence ${d.facility.drug_licence_no}` : ''}
					</span>
				{:else}
					<span class="chip" style:color="var(--color-risk-critical-ink)" title="Without a recorded owner, every transfer involving this facility is blocked.">
						<Scale size={11} /> Owner not recorded
					</span>
				{/if}
				{#each d.staff as person (person.id)}<span class="chip">{person.name} · {person.role}</span>{/each}
			</div>
		{/snippet}
	</PageHeader>

	<div class="space-y-5" class:refreshing={detail.refreshing}>
		<div class="grid gap-3 md:grid-cols-4">
			<div class="panel px-4 py-3 md:col-span-2">
				<p class="mb-2 text-xs font-semibold text-ink-2">{d.series.length} stocked medicines by stock-out risk</p>
				<RiskBar counts={d.risk_counts} />
			</div>
			<Stat label="Below safety stock" value={fmtInt(d.series.filter((s) => s.below_safety_stock).length)} sub="series" />
			<Stat label="Expiry value at risk" value={fmtValue(d.expiry_value_at_risk)} sub="{d.expiry_at_risk.length} batch(es) flagged" href="/expiry-intelligence?facility={d.facility.id}" />
		</div>

		<section class="panel">
			<header class="panel-head">
				<h2 class="panel-title">Stock position</h2>
				<Segmented
					label="Rows"
					bind:value={tab}
					items={[
						{ value: 'risk', label: 'Needs attention', count: d.series.filter((s) => s.risk_level !== 'LOW' || s.below_safety_stock).length },
						{ value: 'all', label: 'All medicines', count: d.series.length }
					]}
				/>
			</header>
			{#if shown.length === 0}
				<EmptyState compact title="Nothing needs attention" body="Every medicine has more than 14 days of projected cover and is above safety stock." />
			{:else}
				<div class="table-wrap max-h-[520px] overflow-y-auto">
					<table class="table">
						<thead>
							<tr>
								<th scope="col">Medicine</th>
								<th scope="col">Risk</th>
								<th scope="col" class="num">Stock-out in</th>
								<th scope="col" class="num">Usable</th>
								<th scope="col" class="num">Safety stock</th>
								<th scope="col" class="num">Demand/day</th>
								<th scope="col">Confidence</th>
								<th scope="col">Signals</th>
							</tr>
						</thead>
						<tbody>
							{#each shown as row (row.snapshot_id)}
								<tr class="row-link" onclick={() => goto(`/inventory/${row.series_id}`)}>
									<td><a href="/inventory/{row.series_id}" class="font-semibold hover:underline">{row.medicine_name}</a><span class="block text-xs text-ink-2">{row.unit}</span></td>
									<td><RiskBadge level={row.risk_level} /></td>
									<td class="num">{fmtDays(row.days_until_stockout)}</td>
									<td class="num">{fmtInt(row.usable_stock)}</td>
									<td class="num muted">{fmtInt(row.safety_stock)}</td>
									<td class="num">{fmtNum(row.forecast_daily_demand, 2)}</td>
									<td><ConfidenceBadge level={row.confidence} showLabel={false} /></td>
									<td><FlagChips flags={row.flag_codes} /></td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{/if}
		</section>

		<div class="grid gap-5 xl:grid-cols-2">
			<section class="panel">
				<header class="panel-head"><h2 class="panel-title">Expiry exposure</h2></header>
				{#if d.expiry_at_risk.length === 0}
					<EmptyState compact title="No batches at expiry risk" />
				{:else}
					<div class="table-wrap">
						<table class="table">
							<thead><tr><th scope="col">Batch</th><th scope="col">Status</th><th scope="col" class="num">Expires</th><th scope="col" class="num">Quantity</th><th scope="col" class="num">Will be used</th><th scope="col" class="num">Surplus</th></tr></thead>
							<tbody>
								{#each d.expiry_at_risk as b (b.batch_id)}
									<tr class="row-link" onclick={() => goto(`/expiry-intelligence?batch=${b.batch_id}`)}>
										<td><span class="font-semibold">{b.medicine_name}</span><span class="code block">{b.batch_no}</span></td>
										<td><RiskBadge level={b.status} /></td>
										<td class="num">{fmtDate(b.expiry_date)}<span class="block text-xs text-ink-2">{b.days_to_expiry} d</span></td>
										<td class="num">{fmtInt(b.quantity)}</td>
										<td class="num">{fmtInt(b.expected_consumption)}</td>
										<td class="num font-semibold">{fmtInt(b.potential_surplus)}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				{/if}
			</section>
			<section class="panel">
				<header class="panel-head"><h2 class="panel-title">Transfers & purchase orders</h2></header>
				{#if d.transfers.length === 0 && d.purchase_orders.length === 0}
					<EmptyState compact title="No transfers or orders" />
				{:else}
					<ul class="divide-y divide-line">
						{#each d.transfers as t (t.id)}
							<li class="flex items-center justify-between gap-3 px-4 py-2.5">
								<div class="min-w-0">
									<a href="/redistribution/{t.id}" class="font-semibold hover:underline">{t.proposal_no}</a>
									<p class="truncate text-xs text-ink-2">
										{fmtInt(t.quantity)} {t.medicine.unit} {t.medicine.name} · {t.source_facility.id === d.facility.id ? `to ${t.destination_facility.name}` : `from ${t.source_facility.name}`}
									</p>
								</div>
								<StatusBadge status={t.status} />
							</li>
						{/each}
						{#each d.purchase_orders as po (po.id)}
							<li class="flex items-center justify-between gap-3 px-4 py-2.5">
								<div class="min-w-0">
									<a href="/procurement?order={po.id}" class="font-semibold hover:underline">{po.po_number}</a>
									<p class="truncate text-xs text-ink-2">
										{po.items.map((i) => `${fmtInt(i.quantity)} ${i.medicine_name}`).join(', ')} · expected {fmtDate(po.expected_date)}{po.overdue ? ' · overdue' : ''}
									</p>
								</div>
								<StatusBadge status={po.status} />
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		</div>
	</div>
{/if}
