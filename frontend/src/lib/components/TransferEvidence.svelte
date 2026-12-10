<script lang="ts">
	import { ArrowRight, Snowflake, Truck } from '@lucide/svelte';
	import type { ImpactWindow, TransferCandidate } from '$lib/api/types';
	import { fmtDate, fmtDays, fmtInt, fmtNum, fmtValue } from '$lib/format';
	import Checks from './Checks.svelte';
	import LegalityBadge from './LegalityBadge.svelte';
	import RiskBadge from './RiskBadge.svelte';

	interface Props {
		candidate: TransferCandidate;
		unit: string;
		recipientName: string;
		donorName: string;
		/** Hide the before/after block when the caller shows a richer outcome view. */
		showImpact?: boolean;
	}

	let { candidate: c, unit, recipientName, donorName, showImpact = true }: Props = $props();

	const COMPONENTS: { key: string; label: string; help: string }[] = [
		{ key: 'donor_surplus', label: 'Donor surplus', help: 'max units the donor can release and stay ≥ safety stock' },
		{ key: 'recipient_need', label: 'Need', help: '' },
		{ key: 'expiry_safe', label: 'Expiry-safe', help: 'max units the recipient uses before (expiry − buffer)' },
		{ key: 'logistics_cap', label: 'Logistics cap', help: 'max units per transfer' }
	];

	const rows: { label: string; get: (w: ImpactWindow) => string; risk?: boolean }[] = [
		{ label: 'Risk', get: (w) => w.risk, risk: true },
		{ label: 'Stock-out in', get: (w) => fmtDays(w.days_until_stockout) },
		{ label: 'Days of cover', get: (w) => (w.cover_days === null ? '—' : fmtNum(w.cover_days, 1)) },
		{ label: 'Unmet demand in window', get: (w) => fmtNum(w.unmet_demand_window, 1) },
		{ label: 'Lowest stock in window', get: (w) => fmtNum(w.min_stock_window, 1) }
	];
	const needLabel = $derived(String(c.components.need_basis ?? 'Recipient need'));
</script>

<div class="space-y-5">
	{#if c.legality}
		{@const l = c.legality}
		<section>
			<h3 class="panel-title mb-2">Legal to execute?</h3>
			<div class="flex flex-wrap items-start gap-x-3 gap-y-1 rounded border border-line bg-panel px-3 py-2">
				<LegalityBadge mode={l.mode} />
				<p class="min-w-0 flex-1 text-sm">{l.reason}.</p>
			</div>
			<p class="mt-1 text-xs text-ink-2">{l.detail}</p>
		</section>
	{/if}

	{#if c.components && 'donor_surplus' in c.components}
	<section>
		<h3 class="panel-title mb-2">How the quantity was chosen</h3>
		<p class="formula">quantity = min(donor surplus, {needLabel.toLowerCase()}, expiry-safe, logistics cap)</p>
		<div class="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
			{#each COMPONENTS as item (item.key)}
				{@const binding = c.binding_constraint === item.key}
				<div class="rounded border px-3 py-2 {binding ? 'border-ink bg-panel shadow-press' : 'border-line bg-sunken/50'}">
					<p class="text-xs text-ink-2">{item.key === 'recipient_need' ? needLabel : item.label}</p>
					<p class="text-lg font-semibold tnum">{fmtInt(Number(c.components[item.key] ?? 0))}</p>
					<p class="text-[0.6875rem] leading-tight text-ink-2">{binding ? 'Binding constraint' : item.help || 'from the projection'}</p>
				</div>
			{/each}
		</div>
		<p class="mt-2 text-sm">
			Result <strong class="tnum">{fmtInt(c.quantity)} {unit}</strong>
			{#if c.requested_quantity !== null && c.requested_quantity !== undefined}<span class="text-ink-2"> · requested {fmtInt(c.requested_quantity)}</span>{/if}
			{#if c.recommended_quantity}<span class="text-ink-2"> · engine recommended {fmtInt(c.recommended_quantity)}</span>{/if}
			<span class="text-ink-2"> · donor protected for {c.components.donor_protection_days} days, recipient window {c.components.recipient_window_days} days</span>
		</p>
		{#if c.unavoidable_shortfall_units > 0}
			<p class="mt-1 text-xs text-risk-high-ink">
				{fmtNum(c.unavoidable_shortfall_units, 1)} units of demand fall before the transfer can arrive and cannot be covered by it.
			</p>
		{/if}
	</section>
	{/if}

	{#if showImpact && c.recipient_impact && c.donor_impact}
		{@const r = c.recipient_impact}
		{@const d = c.donor_impact}
		<section>
			<h3 class="panel-title mb-2">Predicted impact</h3>
			<div class="table-wrap rounded border border-line">
				<table class="table">
					<thead>
						<tr>
							<th scope="col"></th>
							<th scope="col" colspan="2">Recipient · {recipientName}</th>
							<th scope="col" colspan="2">Donor · {donorName}</th>
						</tr>
						<tr>
							<th scope="col"></th><th scope="col">Before</th><th scope="col">After</th><th scope="col">Before</th><th scope="col">After</th>
						</tr>
					</thead>
					<tbody>
						{#each rows as row (row.label)}
							<tr>
								<td class="text-ink-2">{row.label}</td>
								{#each [r.before, r.after, d.before, d.after] as w, i (i)}
									<td class="tnum {i % 2 === 1 ? 'font-semibold' : ''}">
										{#if row.risk}<RiskBadge level={row.get(w)} size="sm" />{:else}{row.get(w)}{/if}
									</td>
								{/each}
							</tr>
						{/each}
						<tr>
							<td class="text-ink-2">Projected expiry wastage</td>
							<td class="tnum">{fmtNum(r.projected_wastage_before, 1)}</td>
							<td class="tnum font-semibold">{fmtNum(r.projected_wastage_after, 1)}</td>
							<td class="tnum">{fmtNum(d.projected_wastage_before, 1)}</td>
							<td class="tnum font-semibold">{fmtNum(d.projected_wastage_after, 1)}</td>
						</tr>
						<tr>
							<td class="text-ink-2">Safety stock</td>
							<td class="tnum" colspan="2">{fmtInt(r.before.safety_stock)}</td>
							<td class="tnum" colspan="2">{fmtInt(d.before.safety_stock)} · usable {fmtInt(d.usable_stock)} → {fmtInt(d.usable_stock_after)}</td>
						</tr>
					</tbody>
				</table>
			</div>
			<p class="mt-1 text-xs text-ink-2">
				Window: recipient {r.before.window_days} days from today, donor {d.before.window_days}-day protection horizon. Same FEFO projection as the stock-out engine.
			</p>
		</section>
	{/if}

	<section>
		<h3 class="panel-title mb-2">Constraint checks</h3>
		<Checks checks={c.checks} />
		{#if c.rejection_reasons.length}
			<ul class="mt-2 space-y-1 text-sm text-risk-critical-ink">
				{#each c.rejection_reasons as reason, i (i)}<li>{reason}</li>{/each}
			</ul>
		{/if}
	</section>

	<div class="grid gap-5 md:grid-cols-2">
		<section>
			<h3 class="panel-title mb-2">Donor batches allocated</h3>
			{#if c.allocations.length}
				<div class="table-wrap rounded border border-line">
					<table class="table">
						<thead><tr><th scope="col">Batch</th><th scope="col" class="num">Expires</th><th scope="col" class="num">Units</th><th scope="col" class="num">Would expire at donor</th></tr></thead>
						<tbody>
							{#each c.allocations as a (a.batch_id)}
								<tr>
									<td class="code">{a.batch_no}</td>
									<td class="num">{fmtDate(a.expiry_date)}</td>
									<td class="num font-semibold">{fmtInt(a.quantity)}</td>
									<td class="num muted">{a.donor_projected_waste ? fmtNum(a.donor_projected_waste, 1) : '—'}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
				<p class="mt-1 text-xs text-ink-2">Batches the donor would otherwise waste go first, then First-Expiry-First-Out.</p>
			{:else}
				<p class="text-sm text-ink-2">No batches allocated.</p>
			{/if}
			{#if c.excluded_batches.length}
				<details class="mt-2 text-xs text-ink-2">
					<summary class="cursor-pointer">{c.excluded_batches.length} batch(es) excluded</summary>
					<ul class="mt-1 list-inside list-disc">
						{#each c.excluded_batches as ex, i (i)}<li>{ex}</li>{/each}
					</ul>
				</details>
			{/if}
		</section>

		<section>
			<h3 class="panel-title mb-2">Transport</h3>
			{#if c.transport}
				<dl class="grid grid-cols-2 gap-y-1 rounded border border-line bg-panel p-3 text-sm">
					<dt class="text-ink-2">Route</dt>
					<dd class="flex items-center gap-1"><Truck size={13} class="text-ink-3" /> {fmtNum(c.transport.road_km, 0)} km road · {fmtNum(c.transport.drive_hours, 1)} h</dd>
					<dt class="text-ink-2">Transit incl. dispatch</dt>
					<dd class="tnum">{c.transport.transit_days} day(s){c.arrival_date ? ` · arrives ${fmtDate(c.arrival_date)}` : ''}</dd>
					<dt class="text-ink-2">Transport cost</dt>
					<dd class="tnum">{fmtValue(c.transport.cost)}</dd>
					<dt class="text-ink-2">Cold chain</dt>
					<dd class="flex items-center gap-1">{#if c.transport.cold_chain_required}<Snowflake size={13} class="text-info" /> Required{:else}Not required{/if}</dd>
				</dl>
			{/if}
		</section>
	</div>

	{#if c.objective}
		{@const o = c.objective}
		<section>
			<h3 class="panel-title mb-2">Objective (lower is better)</h3>
			<p class="formula">{o.formula}</p>
			<div class="mt-2 flex flex-wrap items-center gap-x-6 gap-y-2 text-sm tnum">
				<span>Do nothing <strong>{fmtNum(o.J_do_nothing, 1)}</strong></span>
				<ArrowRight size={14} class="text-ink-3" />
				<span>Transfer <strong>{fmtNum(o.J_transfer, 1)}</strong></span>
				<span class="rounded border border-sage-300 bg-sage-50 px-2 py-0.5">Improvement <strong>{fmtNum(o.improvement, 1)}</strong></span>
			</div>
			<p class="mt-1.5 text-xs text-ink-2 tnum">
				Unmet units {fmtNum(o.U_unmet_units.before, 1)} → {fmtNum(o.U_unmet_units.after, 1)} · wastage units {fmtNum(o.W_wastage_units.before, 1)} →
				{fmtNum(o.W_wastage_units.after, 1)} · transport {fmtValue(o.C_transport_cost)} · weights {Object.entries(o.weights).map(([k, v]) => `${k}=${v}`).join(', ')}
			</p>
		</section>
	{/if}
</div>
