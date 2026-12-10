<script lang="ts">
	import { page } from '$app/state';
	import { Tabs } from '@ark-ui/svelte/tabs';
	import { ArrowLeft, ArrowRight, Ban, Check, CircleCheck, CircleDot, PackageCheck, Sparkles, X } from '@lucide/svelte';
	import { api, newIdempotencyKey } from '$lib/api/client';
	import { Resource } from '$lib/api/resource.svelte';
	import type { AuditEntry, ImpactWindow, OutcomeSnapshot, Page, Proposal } from '$lib/api/types';
	import EmptyState from '$lib/components/EmptyState.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import Modal from '$lib/components/Modal.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import ReasonDialog from '$lib/components/ReasonDialog.svelte';
	import RiskBadge from '$lib/components/RiskBadge.svelte';
	import LegalityBadge from '$lib/components/LegalityBadge.svelte';
	import StatusBadge from '$lib/components/StatusBadge.svelte';
	import TransferEvidence from '$lib/components/TransferEvidence.svelte';
	import { actionLabel, fmtDate, fmtDateTime, fmtDays, fmtInt, fmtNum, fmtValue } from '$lib/format';
	import { PERMISSIONS, session } from '$lib/session.svelte';
	import { notify } from '$lib/toast';

	const id = $derived(Number(page.params.id));
	const proposal = new Resource(() => api.get<Proposal>(`/transfers/${id}`));
	const audit = new Resource(() =>
		session.can(PERMISSIONS.AUDIT_READ)
			? api.get<Page<AuditEntry>>('/audit-logs', { entity_type: 'transfer_proposal', entity_id: String(id), limit: 50 })
			: Promise.resolve(undefined)
	);
	$effect(() => {
		void id;
		void session.revision;
		void proposal.load();
		void audit.load();
	});

	let busy = $state<string | null>(null);
	let confirm = $state<'approve' | 'complete' | null>(null);
	let confirmOpen = $state(false);
	let rejectOpen = $state(false);
	let cancelOpen = $state(false);
	let actionKey = newIdempotencyKey();

	function ask(kind: 'approve' | 'complete') {
		confirm = kind;
		actionKey = newIdempotencyKey();
		confirmOpen = true;
	}

	async function transition(action: 'approve' | 'complete' | 'reject' | 'cancel', body?: { reason: string }) {
		busy = action;
		try {
			const result = await api.post<Proposal>(`/transfers/${id}/${action}`, body, body ? newIdempotencyKey() : actionKey);
			const messages = {
				approve: ['Transfer approved', `Constraints re-verified; ${fmtInt(result.quantity)} units reserved at ${result.source_facility.name}.`],
				complete: ['Transfer completed', 'Ledger entries written at both facilities and forecasts recalculated.'],
				reject: ['Transfer rejected', 'No stock was reserved or moved.'],
				cancel: ['Transfer cancelled', 'Any reservations were released.']
			} as const;
			const [title, description] = messages[action];
			notify.success(title, description);
			confirmOpen = false;
			session.touch();
		} catch (error) {
			notify.error(`Could not ${action} the transfer`, error);
			if (body) throw error;
		} finally {
			busy = null;
		}
	}

	const p = $derived(proposal.data);
	const canApprove = $derived(p ? session.canWriteFor(PERMISSIONS.TRANSFER_APPROVE, p.source_facility.id) : false);
	const canComplete = $derived(
		p ? session.canWriteFor(PERMISSIONS.TRANSFER_COMPLETE, p.source_facility.id) || session.canWriteFor(PERMISSIONS.TRANSFER_COMPLETE, p.destination_facility.id) : false
	);
	const canCancel = $derived(p ? session.can(PERMISSIONS.TRANSFER_CREATE) : false);
	const actor = (userId: number | null) => (userId === null ? 'System' : (p?.actors?.[String(userId)] ?? `User ${userId}`));

	const steps = $derived.by(() => {
		if (!p) return [];
		const list: { label: string; at: string | null; by: number | null; state: 'done' | 'current' | 'todo' | 'stopped'; note?: string }[] = [
			{ label: 'Proposed', at: p.created_at, by: p.created_by, state: 'done' }
		];
		if (p.status === 'REJECTED') {
			list.push({ label: 'Rejected', at: p.rejected_at, by: p.rejected_by, state: 'stopped', note: p.rejection_reason ?? undefined });
			return list;
		}
		list.push({
			label: 'Approved',
			at: p.approved_at,
			by: p.approved_by,
			state: p.approved_at ? 'done' : p.status === 'PENDING_APPROVAL' ? 'current' : 'todo'
		});
		if (p.status === 'CANCELLED') {
			list.push({ label: 'Cancelled', at: p.cancelled_at, by: p.cancelled_by, state: 'stopped' });
			return list;
		}
		list.push({ label: 'Completed', at: p.completed_at, by: p.completed_by, state: p.completed_at ? 'done' : p.status === 'APPROVED' ? 'current' : 'todo' });
		return list;
	});

	type OutcomeRow = { label: string; before: (w: ImpactWindow) => string; predicted: (w: ImpactWindow) => string; actual: (o: OutcomeSnapshot) => string; risk?: boolean };
	const outcomeRows: OutcomeRow[] = [
		{ label: 'Risk', before: (w) => w.risk, predicted: (w) => w.risk, actual: (o) => o.risk, risk: true },
		{ label: 'Stock-out in', before: (w) => fmtDays(w.days_until_stockout), predicted: (w) => fmtDays(w.days_until_stockout), actual: (o) => fmtDays(o.days_until_stockout) },
		{
			label: 'Days of cover',
			before: (w) => (w.cover_days === null ? '—' : fmtNum(w.cover_days, 1)),
			predicted: (w) => (w.cover_days === null ? '—' : fmtNum(w.cover_days, 1)),
			actual: (o) => (o.cover_days === null ? '—' : fmtNum(o.cover_days, 1))
		}
	];
</script>

<svelte:head><title>{p ? p.proposal_no : 'Transfer'} · MedFlux</title></svelte:head>

<a href="/redistribution?view=proposals" class="mb-3 inline-flex items-center gap-1 text-xs font-semibold text-ink-2 hover:text-ink"><ArrowLeft size={13} /> Transfer proposals</a>

{#if proposal.initialLoading}
	<Loading />
{:else if proposal.error && !p}
	<ErrorState message={proposal.error} retry={() => proposal.load()} />
{:else if p}
	<PageHeader
		eyebrow="Transfer proposal {p.proposal_no} · {p.mode === 'WASTAGE_PREVENTION' ? 'wastage prevention' : 'shortage'}"
		title="{fmtInt(p.quantity)} {p.medicine.unit} · {p.medicine.name}"
	>
		{#snippet meta()}
			<p class="mt-1 flex flex-wrap items-center gap-2 text-sm text-ink-2">
				<StatusBadge status={p.status} />
				<LegalityBadge mode={p.legality_mode} />
				<a class="hover:underline" href="/facilities/{p.source_facility.id}">{p.source_facility.name}</a>
				<ArrowRight size={13} />
				<a class="hover:underline" href="/facilities/{p.destination_facility.id}">{p.destination_facility.name}</a>
				<span>· {p.transit_days ?? '—'} day(s) transit · transport {fmtValue(p.transport_cost)}{p.expected_arrival_date ? ` · arrives ${fmtDate(p.expected_arrival_date)}` : ''}</span>
			</p>
		{/snippet}
		{#snippet actions()}
			{#if p.status === 'PENDING_APPROVAL' && canApprove}
				<button type="button" class="btn btn-primary" disabled={busy !== null} onclick={() => ask('approve')}><Check size={14} /> Approve</button>
				<button type="button" class="btn btn-danger" disabled={busy !== null} onclick={() => (rejectOpen = true)}><X size={14} /> Reject</button>
			{/if}
			{#if p.status === 'APPROVED' && canComplete}
				<button type="button" class="btn btn-primary" disabled={busy !== null} onclick={() => ask('complete')}><PackageCheck size={14} /> Record completion</button>
			{/if}
			{#if (p.status === 'PENDING_APPROVAL' || p.status === 'APPROVED') && canCancel}
				<button type="button" class="btn btn-ghost" disabled={busy !== null} onclick={() => (cancelOpen = true)}><Ban size={14} /> Cancel</button>
			{/if}
			<a class="btn" href="/decisions?facility={p.destination_facility.id}&medicine={p.medicine.id}"><Sparkles size={14} /> Brief</a>
		{/snippet}
	</PageHeader>

	{#if p.status === 'PENDING_APPROVAL' && !canApprove}
		<p class="mb-4 text-xs text-ink-2">Awaiting approval by an authorised approver for {p.source_facility.name} (the donor).</p>
	{/if}

	<div class="space-y-5" class:refreshing={proposal.refreshing}>
		<section class="panel">
			<ol class="grid gap-px bg-line sm:grid-cols-3">
				{#each steps as step (step.label)}
					<li class="bg-panel px-4 py-3">
						<p class="flex items-center gap-1.5 text-sm font-semibold">
							{#if step.state === 'done'}
								<CircleCheck size={15} class="text-risk-low" />
							{:else if step.state === 'stopped'}
								<Ban size={15} class="text-risk-critical" />
							{:else if step.state === 'current'}
								<CircleDot size={15} class="text-risk-high" />
							{:else}
								<CircleDot size={15} class="text-ink-3" />
							{/if}
							{step.label}
							{#if step.state === 'current'}<span class="text-xs font-normal text-ink-2">· next step</span>{/if}
						</p>
						{#if step.at}
							<p class="mt-0.5 text-xs text-ink-2">{actor(step.by)} · {fmtDateTime(step.at)}</p>
						{:else}
							<p class="mt-0.5 text-xs text-ink-3">Not yet</p>
						{/if}
						{#if step.note}<p class="mt-1 text-xs">Reason: {step.note}</p>{/if}
					</li>
				{/each}
			</ol>
			{#if p.notes}<p class="border-t border-line px-4 py-2 text-sm"><span class="text-ink-2">Notes:</span> {p.notes}</p>{/if}
		</section>

		{#if p.outcome}
			{@const o = p.outcome}
			<section class="panel border-sage-500">
				<header class="panel-head bg-sage-50">
					<div>
						<h2 class="panel-title">Closed-loop outcome</h2>
						<p class="panel-sub mt-0.5">Forecasts recalculated from the ledger after completion (as of {fmtDate(o.recalculated_as_of)}), compared with what was predicted at approval.</p>
					</div>
				</header>
				<div class="grid gap-5 p-4 lg:grid-cols-2">
					{#each [
						{ name: `Recipient · ${p.destination_facility.name}`, before: o.recipient.before, predicted: o.predicted_after.recipient, actual: o.recipient.after_completion },
						{ name: `Donor · ${p.source_facility.name}`, before: o.donor.before, predicted: o.predicted_after.donor, actual: o.donor.after_completion }
					] as side (side.name)}
						<div>
							<h3 class="mb-2 text-sm font-semibold">{side.name}</h3>
							<div class="table-wrap rounded border border-line">
								<table class="table">
									<thead><tr><th scope="col"></th><th scope="col">Before</th><th scope="col">Predicted</th><th scope="col">Actual after completion</th></tr></thead>
									<tbody>
										{#each outcomeRows as row (row.label)}
											<tr>
												<td class="text-ink-2">{row.label}</td>
												{#if row.risk}
													<td><RiskBadge level={row.before(side.before)} size="sm" /></td>
													<td><RiskBadge level={row.predicted(side.predicted)} size="sm" /></td>
													<td><RiskBadge level={row.actual(side.actual)} size="sm" /></td>
												{:else}
													<td class="tnum">{row.before(side.before)}</td>
													<td class="tnum">{row.predicted(side.predicted)}</td>
													<td class="tnum font-semibold">{row.actual(side.actual)}</td>
												{/if}
											</tr>
										{/each}
										<tr>
											<td class="text-ink-2">Usable stock now</td>
											<td colspan="2"></td>
											<td class="tnum font-semibold">{fmtInt(side.actual.usable_stock)} <span class="font-normal text-ink-2">· safety {fmtInt(side.actual.safety_stock)}</span></td>
										</tr>
									</tbody>
								</table>
							</div>
						</div>
					{/each}
				</div>
				<p class="border-t border-line px-4 py-2 text-xs text-ink-2">
					Ledger: {#each o.ledger as l, i (l.out_movement_id)}{i > 0 ? '; ' : ''}TRANSFER_OUT #{l.out_movement_id} and TRANSFER_IN #{l.in_movement_id} ({fmtInt(l.quantity)} units, new batch #{l.in_batch_id}){/each}.
				</p>
			</section>
		{/if}

		<section class="panel">
			<header class="panel-head"><h2 class="panel-title">Batches in this transfer</h2></header>
			<div class="table-wrap">
				<table class="table">
					<thead><tr><th scope="col">Donor batch</th><th scope="col" class="num">Expires</th><th scope="col" class="num">Quantity</th><th scope="col">At recipient</th></tr></thead>
					<tbody>
						{#each p.items as item (item.id)}
							<tr>
								<td class="code">{item.batch_no}</td>
								<td class="num">{fmtDate(item.expiry_date)}</td>
								<td class="num font-semibold">{fmtInt(item.quantity)}</td>
								<td class="text-xs text-ink-2">{item.destination_batch_id ? `Received as batch #${item.destination_batch_id} (same expiry)` : p.status === 'APPROVED' ? 'Reserved at donor, in transit' : 'Not moved'}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		</section>

		<section class="panel">
			<header class="panel-head">
				<div>
					<h2 class="panel-title">Evidence and constraint validation</h2>
					<p class="panel-sub mt-0.5">Validated against live stock when proposed and again, on the exact batches, at approval.</p>
				</div>
			</header>
			<div class="panel-body">
				{#if p.evidence}
					<Tabs.Root defaultValue={p.approval_validation ? 'approval' : 'creation'} lazyMount>
						<Tabs.List class="tab-list mb-4">
							{#if p.approval_validation}<Tabs.Trigger value="approval" class="tab-trigger">At approval</Tabs.Trigger>{/if}
							<Tabs.Trigger value="creation" class="tab-trigger">When proposed{p.evidence.validated_as_of ? ` · ${fmtDate(p.evidence.validated_as_of)}` : ''}</Tabs.Trigger>
						</Tabs.List>
						{#if p.approval_validation}
							<Tabs.Content value="approval">
								<TransferEvidence candidate={p.approval_validation} unit={p.medicine.unit} recipientName={p.destination_facility.name} donorName={p.source_facility.name} />
							</Tabs.Content>
						{/if}
						<Tabs.Content value="creation">
							<TransferEvidence candidate={p.evidence} unit={p.medicine.unit} recipientName={p.destination_facility.name} donorName={p.source_facility.name} />
						</Tabs.Content>
					</Tabs.Root>
				{:else}
					<EmptyState compact title="No evidence recorded" />
				{/if}
			</div>
		</section>

		{#if session.can(PERMISSIONS.AUDIT_READ)}
			<section class="panel">
				<header class="panel-head"><h2 class="panel-title">Audit trail</h2></header>
				{#if audit.data?.items.length}
					<ul class="divide-y divide-line">
						{#each audit.data.items as entry (entry.id)}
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
					<EmptyState compact title="No audit entries" />
				{/if}
			</section>
		{/if}
	</div>

	<Modal
		bind:open={confirmOpen}
		size="sm"
		title={confirm === 'approve' ? 'Approve transfer' : 'Record completion'}
		description={confirm === 'approve'
			? `Every constraint is re-checked against current stock. If they hold, ${fmtInt(p.quantity)} units are reserved at ${p.source_facility.name}.`
			: `Confirms dispatch and receipt: ${fmtInt(p.quantity)} units leave ${p.source_facility.name} and arrive at ${p.destination_facility.name} as new batches with the original expiry.`}
	>
		<p class="text-sm text-ink-2">This action is recorded in the audit log under your name.</p>
		{#snippet footer()}
			<button type="button" class="btn btn-ghost" onclick={() => (confirmOpen = false)}>Back</button>
			<button type="button" class="btn btn-primary" disabled={busy !== null} onclick={() => confirm && transition(confirm)}>
				{busy ? 'Working…' : confirm === 'approve' ? 'Approve and reserve' : 'Record completion'}
			</button>
		{/snippet}
	</Modal>
	<ReasonDialog bind:open={rejectOpen} title="Reject transfer" confirmLabel="Reject" danger onconfirm={(reason) => transition('reject', { reason })} />
	<ReasonDialog
		bind:open={cancelOpen}
		title="Cancel transfer"
		description={p.status === 'APPROVED' ? 'Reserved donor stock is released.' : undefined}
		confirmLabel="Cancel transfer"
		danger
		onconfirm={(reason) => transition('cancel', { reason })}
	/>
{/if}
