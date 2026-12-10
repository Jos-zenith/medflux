<script lang="ts">
	import { page } from '$app/state';
	import { ArrowLeft, ArrowRight, Ban, Check, ShoppingCart, Sparkles, TriangleExclamationPoint } from '@lucide/svelte';
	import { api, newIdempotencyKey } from '$lib/api/client';
	import { Resource } from '$lib/api/resource.svelte';
	import type { AuditEntry, Page, ProcurementDetail, PurchaseOrder } from '$lib/api/types';
	import EmptyState from '$lib/components/EmptyState.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import Modal from '$lib/components/Modal.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import ReasonDialog from '$lib/components/ReasonDialog.svelte';
	import SimulatedTag from '$lib/components/SimulatedTag.svelte';
	import StatusBadge from '$lib/components/StatusBadge.svelte';
	import { actionLabel, fmtDate, fmtDateTime, fmtInt, fmtNum, fmtPct, fmtValue } from '$lib/format';
	import { PERMISSIONS, session } from '$lib/session.svelte';
	import { notify } from '$lib/toast';

	const id = $derived(Number(page.params.id));
	const detail = new Resource(() => api.get<ProcurementDetail>(`/procurement/recommendations/${id}`));
	$effect(() => {
		void id;
		void session.revision;
		void detail.load();
	});

	const d = $derived(detail.data);
	const calc = $derived(d?.evidence.calculation);
	const unit = $derived(d?.medicine.unit ?? 'units');

	// Audit entries for the recommendation (dismissal) and for the order raised from it.
	const audit = new Resource(async () => {
		if (!session.can(PERMISSIONS.AUDIT_READ) || !d) return [] as AuditEntry[];
		const [recommendation, order] = await Promise.all([
			api.get<Page<AuditEntry>>('/audit-logs', { entity_type: 'recommendation', entity_id: String(d.id), limit: 20 }),
			d.purchase_order
				? api.get<Page<AuditEntry>>('/audit-logs', { entity_type: 'purchase_order', entity_id: String(d.purchase_order.id), limit: 20 })
				: Promise.resolve({ items: [] as AuditEntry[] })
		]);
		return [...recommendation.items, ...order.items].sort((a, b) => b.created_at.localeCompare(a.created_at));
	});
	$effect(() => {
		void d?.id;
		void d?.status;
		void audit.load();
	});

	const canOrder = $derived(session.can(PERMISSIONS.PROCUREMENT_ORDER));
	const isOpen = $derived(d?.status === 'OPEN');
	const offsetPending = $derived(d ? d.transfer_offset > 0 && d.transfers.some((t) => t.status === 'OPEN') : false);

	// --- Raise an order ---------------------------------------------------------------------------
	let orderOpen = $state(false);
	let quantity = $state(0);
	let notes = $state('');
	let ordering = $state(false);
	let orderKey = newIdempotencyKey();
	const quantityValid = $derived(Number.isInteger(quantity) && quantity > 0 && quantity <= 10_000_000);

	function openOrder() {
		quantity = d?.gross_need ?? 0;
		notes = '';
		orderKey = newIdempotencyKey();
		orderOpen = true;
	}

	async function raiseOrder() {
		if (!d || !quantityValid) return;
		ordering = true;
		try {
			const order = await api.post<PurchaseOrder>(
				'/procurement/orders',
				{ recommendation_id: d.id, items: [{ medicine_id: d.medicine.id, quantity }], notes: notes.trim() },
				orderKey
			);
			notify.success(`Purchase order ${order.po_number} raised`, 'It now counts as inbound supply in every forecast, so this need will not be ordered twice.');
			orderOpen = false;
			session.touch();
		} catch (error) {
			notify.error('Could not raise the order', error);
		} finally {
			ordering = false;
		}
	}

	// --- Reject -----------------------------------------------------------------------------------
	let rejectOpen = $state(false);
	async function reject(reason: string) {
		try {
			await api.post(`/recommendations/${id}/dismiss`, { reason });
			notify.info('Recommendation rejected', 'Your reason is recorded in the audit log. No order was raised.');
			session.touch();
		} catch (error) {
			notify.error('Could not reject the recommendation', error);
			throw error;
		}
	}
</script>

<svelte:head><title>{d ? `Order ${d.medicine.name}` : 'Procurement'} · MedFlux</title></svelte:head>

<a href="/procurement" class="mb-3 inline-flex items-center gap-1 text-xs font-semibold text-ink-2 hover:text-ink"><ArrowLeft size={13} /> Procurement planning</a>

{#if detail.initialLoading}
	<Loading />
{:else if detail.error && !d}
	<ErrorState message={detail.error} retry={() => detail.load()} title="Could not load this recommendation" />
{:else if d && calc}
	<PageHeader eyebrow="Procurement recommendation #{d.id} · {d.priority.toLowerCase()} priority" title="{d.medicine.name} for {d.facility.name}">
		{#snippet meta()}
			<p class="mt-1 flex flex-wrap items-center gap-2 text-sm text-ink-2">
				<StatusBadge status={d.status} />
				<span>Supplier {d.supplier?.name ?? '—'} · {d.lead_time_days ?? '—'} day lead time</span>
				<SimulatedTag />
			</p>
		{/snippet}
		{#snippet actions()}
			{#if isOpen && canOrder}
				<button type="button" class="btn btn-primary" onclick={openOrder}><ShoppingCart size={14} /> Raise purchase order</button>
				<button type="button" class="btn btn-danger" onclick={() => (rejectOpen = true)}><Ban size={14} /> Reject</button>
			{/if}
			<a class="btn" href="/decisions?recommendation={d.id}"><Sparkles size={14} /> Brief</a>
		{/snippet}
	</PageHeader>

	{#if isOpen && !canOrder}
		<p class="mb-4 text-xs text-ink-2">Raising or rejecting an order needs the procurement:order permission (procurement officer or administrator).</p>
	{/if}

	<div class="space-y-5" class:refreshing={detail.refreshing}>
		<section class="panel">
			<header class="panel-head">
				<div>
					<h2 class="panel-title">Gross need → net order</h2>
					<p class="panel-sub mt-0.5">The order the engine sizes, the part open transfers could supply instead, and what is left to buy.</p>
				</div>
			</header>
			<div class="grid items-stretch gap-px bg-line md:grid-cols-[1fr_auto_1fr_auto_1fr]">
				<div class="bg-panel px-5 py-4">
					<p class="text-xs font-semibold text-ink-2">Gross need</p>
					<p class="mt-1 text-3xl leading-none font-semibold tnum">{fmtInt(d.gross_need)}</p>
					<p class="mt-1 text-xs text-ink-2">{unit} · est. value {fmtValue(d.estimated_value)}</p>
				</div>
				<div class="flex items-center bg-panel px-2 text-ink-3"><span class="text-lg font-semibold">−</span></div>
				<div class="bg-panel px-5 py-4">
					<p class="text-xs font-semibold text-ink-2">Transfer offset</p>
					<p class="mt-1 text-3xl leading-none font-semibold tnum">{fmtInt(d.transfer_offset)}</p>
					<p class="mt-1 text-xs text-ink-2">{d.transfers.length ? `${unit} from ${d.transfers.map((t) => t.source_facility?.name ?? 'a donor').join(', ')}` : 'no transfer available'}</p>
				</div>
				<div class="flex items-center bg-panel px-2 text-ink-3"><span class="text-lg font-semibold">=</span></div>
				<div class="bg-sage-50 px-5 py-4">
					<p class="text-xs font-semibold text-ink-2">Net order if the transfer is approved</p>
					<p class="mt-1 text-3xl leading-none font-semibold tnum">{fmtInt(d.net_order)}</p>
					<p class="mt-1 text-xs text-ink-2">{unit} · est. value {fmtValue(d.net_estimated_value)}</p>
				</div>
			</div>
			{#if offsetPending}
				<p class="border-t border-line px-4 py-2 text-sm">
					The offset assumes the transfer is approved. Until it is, ordering the gross quantity is the safe choice; once it is approved, re-running the engine counts it as inbound stock and this order shrinks automatically, so nothing is bought twice.
				</p>
			{/if}
		</section>

		<div class="grid gap-5 lg:grid-cols-2">
			<section class="panel">
				<header class="panel-head"><h2 class="panel-title">How the quantity was calculated</h2></header>
				<div class="panel-body space-y-4 text-sm">
					<div>
						<p class="formula">{calc.target_stock.formula}</p>
						<p class="mt-1.5 tnum">
							{fmtNum(calc.target_stock.daily_demand, 2)}/day × ({calc.target_stock.lead_time_days} lead + {calc.target_stock.review_period_days} review days) + safety stock
							{fmtInt(calc.target_stock.safety_stock)} = <strong>{fmtNum(calc.target_stock.value, 1)}</strong> target stock
						</p>
					</div>
					<div>
						<p class="formula">{calc.inventory_position.formula}</p>
						<dl class="mt-1.5 grid grid-cols-[1fr_auto] gap-x-4 gap-y-0.5 tnum">
							<dt class="text-ink-2">On hand</dt><dd class="text-right">{fmtInt(calc.inventory_position.on_hand)}</dd>
							<dt class="text-ink-2">+ Confirmed inbound orders</dt><dd class="text-right">{fmtInt(calc.inventory_position.confirmed_inbound_po)}</dd>
							<dt class="text-ink-2">+ Approved inbound transfers</dt><dd class="text-right">{fmtInt(calc.inventory_position.approved_inbound_transfers)}</dd>
							<dt class="text-ink-2">− Reserved for clinical use</dt><dd class="text-right">{fmtInt(calc.inventory_position.reserved_clinical)}</dd>
							<dt class="text-ink-2">− Committed to outbound transfers</dt><dd class="text-right">{fmtInt(calc.inventory_position.committed_outbound)}</dd>
							<dt class="text-ink-2">− Will expire before use</dt><dd class="text-right">{fmtNum(calc.inventory_position.expiring_unusable, 1)}</dd>
							<dt class="font-semibold">= Inventory position</dt><dd class="text-right font-semibold">{fmtNum(calc.inventory_position.value, 1)}</dd>
						</dl>
					</div>
					<div>
						<p class="formula">{calc.reorder_quantity.formula}</p>
						<p class="mt-1.5 tnum">{fmtNum(calc.target_stock.value, 1)} − {fmtNum(calc.inventory_position.value, 1)} = {fmtNum(calc.reorder_quantity.raw, 2)} → <strong>order {fmtInt(calc.reorder_quantity.value)} {unit}</strong></p>
					</div>
				</div>
			</section>

			<div class="space-y-5">
				<section class="panel">
					<header class="panel-head"><h2 class="panel-title">Timing</h2></header>
					<div class="panel-body text-sm">
						{#if d.order_by_date}
							<p class="tnum"><strong>Order by {fmtDate(d.order_by_date)}</strong> · supplier lead time {d.lead_time_days} days · stock-out projected in {d.days_until_stockout} day(s)</p>
							{#if d.days_short > 0}
								<p class="mt-1.5 flex items-start gap-1.5 text-risk-critical-ink">
									<TriangleExclamationPoint size={15} class="mt-0.5 shrink-0" />
									Even an order placed today arrives {d.days_short} day(s) after the projected stock-out. That gap can only be closed by a transfer or an emergency supply, not by this order.
								</p>
							{/if}
						{:else}
							<p>No stock-out is projected within the planning horizon; this order restores target stock.</p>
						{/if}
						<p class="mt-2 text-xs text-ink-2">{calc.urgency.reason} <span class="text-ink-3">({calc.urgency.rule})</span></p>
					</div>
				</section>

				<section class="panel">
					<header class="panel-head"><h2 class="panel-title">Transfers that offset this order</h2></header>
					{#if d.transfers.length === 0}
						<EmptyState compact title="No transfer can supply this series" body="No eligible donor was found, so the full gross need has to be bought." />
					{:else}
						<ul class="divide-y divide-line text-sm">
							{#each d.transfers as t (t.id)}
								<li class="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5">
									<span class="font-semibold tnum">{fmtInt(t.quantity)} {unit}</span>
									<span class="text-ink-2">from {t.source_facility?.name ?? '—'}</span>
									<StatusBadge status={t.status} />
									<a class="link ml-auto inline-flex items-center gap-1 text-xs" href="/redistribution?rec={t.id}">Evidence <ArrowRight size={12} /></a>
								</li>
							{/each}
						</ul>
					{/if}
				</section>

				<section class="panel">
					<header class="panel-head"><h2 class="panel-title">Already counted</h2></header>
					{#if calc.open_orders.length === 0}
						<EmptyState compact title="No open purchase orders for this series" />
					{:else}
						<ul class="divide-y divide-line text-sm">
							{#each calc.open_orders as o (o.reference)}
								<li class="flex items-center gap-3 px-4 py-2.5">
									<span class="code">{o.reference}</span> {fmtInt(o.quantity)} {unit} · expected {fmtDate(o.eta)}
									{#if o.overdue}<span class="text-xs text-risk-critical-ink">overdue</span>{/if}
								</li>
							{/each}
						</ul>
					{/if}
				</section>
			</div>
		</div>

		<section class="panel">
			<header class="panel-head"><h2 class="panel-title">Decision record</h2></header>
			<div class="panel-body text-sm">
				<p>{d.explanation}</p>
				{#if d.purchase_order}
					<p class="mt-3 flex items-center gap-2"><Check size={15} class="text-risk-low" /> Order raised: <a class="link" href="/procurement?order={d.purchase_order.id}">{d.purchase_order.po_number}</a> <StatusBadge status={d.purchase_order.status} /></p>
				{/if}
				{#if d.dismissal}
					<p class="mt-3 flex items-start gap-2"><Ban size={15} class="mt-0.5 text-risk-critical" /> Rejected: “{d.dismissal.reason}”</p>
				{/if}
			</div>
			{#if session.can(PERMISSIONS.AUDIT_READ)}
				<div class="divider"></div>
				{#if audit.data?.length}
					<ul class="divide-y divide-line">
						{#each audit.data as entry (entry.id)}
							<li class="flex flex-wrap items-baseline gap-x-3 px-4 py-2 text-sm">
								<span class="font-semibold">{actionLabel(entry.action)}</span>
								<span class="text-ink-2">{entry.user_name ?? 'System'}</span>
								<span class="ml-auto text-xs text-ink-2">{fmtDateTime(entry.created_at)}</span>
								{#if entry.details?.reason}<p class="w-full text-xs text-ink-2">Reason: {String(entry.details.reason)}</p>{/if}
							</li>
						{/each}
					</ul>
				{:else if audit.error}
					<div class="p-4"><ErrorState message={audit.error} retry={() => audit.load()} /></div>
				{:else}
					<p class="px-4 py-3 text-xs text-ink-2">No decision has been recorded for this recommendation yet. Raising or rejecting it writes an audit entry.</p>
				{/if}
			{/if}
		</section>
	</div>

	<Modal
		bind:open={orderOpen}
		size="sm"
		title="Raise purchase order"
		description="Creates a submitted order with {d.supplier?.name ?? 'the supplier'}. It counts as inbound supply immediately."
	>
		<form
			id="order-form"
			class="space-y-3"
			onsubmit={(e) => {
				e.preventDefault();
				void raiseOrder();
			}}
		>
			<div class="field">
				<label class="label" for="order-qty">Quantity ({unit})</label>
				<input id="order-qty" class="input tnum" type="number" min="1" step="1" bind:value={quantity} aria-invalid={!quantityValid} />
				<div class="flex flex-wrap gap-2 pt-1">
					<button type="button" class="btn btn-sm" onclick={() => (quantity = d.gross_need)}>Gross {fmtInt(d.gross_need)}</button>
					{#if d.transfer_offset > 0}
						<button type="button" class="btn btn-sm" onclick={() => (quantity = d.net_order)}>Net of transfer {fmtInt(d.net_order)}</button>
					{/if}
				</div>
				<p class="hint">
					Estimated value {fmtValue(quantity > 0 ? (d.estimated_value / d.gross_need) * quantity : 0)} ({fmtPct(d.gross_need ? quantity / d.gross_need : 0)} of the recommended quantity).
					{#if d.transfer_offset > 0}Order the net quantity only if you are relying on the transfer being approved.{/if}
				</p>
			</div>
			<div class="field">
				<label class="label" for="order-notes">Note (optional, kept on the order)</label>
				<textarea id="order-notes" class="textarea" bind:value={notes} maxlength="500"></textarea>
			</div>
		</form>
		{#snippet footer()}
			<button type="button" class="btn btn-ghost" onclick={() => (orderOpen = false)}>Back</button>
			<button type="submit" form="order-form" class="btn btn-primary" disabled={!quantityValid || ordering}>{ordering ? 'Raising…' : 'Raise order'}</button>
		{/snippet}
	</Modal>
	<ReasonDialog
		bind:open={rejectOpen}
		title="Reject this recommendation"
		description="No order is raised. The recommendation is closed and your reason is written to the audit log."
		confirmLabel="Reject"
		danger
		onconfirm={reject}
	/>
{/if}
