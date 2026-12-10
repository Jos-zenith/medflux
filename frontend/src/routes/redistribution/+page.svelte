<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { ArrowLeftRight, ArrowRight, FlaskConical, Play, ShoppingCart, Sparkles, X } from '@lucide/svelte';
	import { api } from '$lib/api/client';
	import { getFacilities } from '$lib/api/lookups';
	import { Resource } from '$lib/api/resource.svelte';
	import type { FacilitySummary, Page, Proposal, Recommendation, RecommendationRun } from '$lib/api/types';
	import EmptyState from '$lib/components/EmptyState.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import LegalityBadge from '$lib/components/LegalityBadge.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Pagination from '$lib/components/Pagination.svelte';
	import ProposeTransferDialog from '$lib/components/ProposeTransferDialog.svelte';
	import ReasonDialog from '$lib/components/ReasonDialog.svelte';
	import RiskBadge from '$lib/components/RiskBadge.svelte';
	import Segmented from '$lib/components/Segmented.svelte';
	import SelectField from '$lib/components/SelectField.svelte';
	import StatusBadge from '$lib/components/StatusBadge.svelte';
	import TransferEvidence from '$lib/components/TransferEvidence.svelte';
	import { fmtDate, fmtDateTime, fmtDays, fmtInt, fmtNum, fmtValue } from '$lib/format';
	import { PERMISSIONS, session } from '$lib/session.svelte';
	import { notify } from '$lib/toast';

	interface UnresolvedShortage {
		facility_id: number;
		facility_name: string;
		medicine_id: number;
		medicine_name: string;
		risk: string;
		days_until_stockout: number | null;
		donors_evaluated: number;
		reasons: string[];
	}
	interface RunSummary {
		recommendations?: number;
		by_mode?: Record<string, number>;
		units_proposed?: number;
		wastage_avoided_units?: number;
		objective_improvement?: number;
		pairs_evaluated?: number;
		recipients_considered?: number;
		unresolved_shortages?: UnresolvedShortage[];
	}

	const view = $derived(page.url.searchParams.get('view') ?? 'recommendations');
	function setView(value: string) {
		const params = new URLSearchParams(page.url.searchParams);
		params.set('view', value);
		params.delete('rec');
		goto(`?${params}`, { replaceState: true, noScroll: true, keepFocus: true });
	}

	let facilities = $state<FacilitySummary[]>([]);
	$effect(() => {
		getFacilities().then((list) => (facilities = list)).catch(() => {});
	});
	const facilityItems = $derived([{ value: '', label: 'All facilities' }, ...facilities.map((f) => ({ value: String(f.id), label: f.name }))]);

	// --- Engine run -------------------------------------------------------------------------------
	const latest = new Resource(() => api.get<RecommendationRun | null>('/redistribution/latest-run'));
	$effect(() => {
		void session.revision;
		void latest.load();
	});
	const summary = $derived((latest.data?.summary ?? {}) as RunSummary);
	let running = $state(false);
	async function runEngine() {
		running = true;
		try {
			const result = await api.post<{ run: RecommendationRun; total: number }>('/redistribution/run');
			const s = result.run.summary as RunSummary;
			notify.success(`Redistribution run #${result.run.id} complete`, `${fmtInt(s.recommendations ?? 0)} recommendations from ${fmtInt(s.pairs_evaluated ?? 0)} donor–recipient pairs. Open recommendations were replaced.`);
			session.touch();
		} catch (error) {
			notify.error('Redistribution run failed', error);
		} finally {
			running = false;
		}
	}

	// --- Recommendations --------------------------------------------------------------------------
	let mode = $state('');
	let recFacility = $state('');
	const recs = new Resource(() =>
		api.get<Page<Recommendation>>('/recommendations', { type: 'TRANSFER', status: 'OPEN', mode: mode || undefined, facility_id: recFacility || undefined, limit: 200 })
	);
	$effect(() => {
		void session.revision;
		if (view === 'recommendations') void recs.load();
	});
	const recId = $derived(Number(page.url.searchParams.get('rec')) || null);
	const selectedId = $derived(recId ?? recs.data?.items[0]?.id ?? null);
	const rec = new Resource(() => (selectedId ? api.get<Recommendation>(`/recommendations/${selectedId}`) : Promise.resolve(undefined)));
	$effect(() => {
		void session.revision;
		if (selectedId && view === 'recommendations') void rec.load();
	});
	function selectRec(id: number) {
		const params = new URLSearchParams(page.url.searchParams);
		params.set('rec', String(id));
		goto(`?${params}`, { replaceState: true, noScroll: true, keepFocus: true });
	}

	const canPropose = $derived(session.can(PERMISSIONS.TRANSFER_CREATE));
	let proposeOpen = $state(false);
	let dismissOpen = $state(false);
	async function dismiss(reason: string) {
		if (!rec.data) return;
		try {
			await api.post(`/recommendations/${rec.data.id}/dismiss`, { reason });
			notify.info('Recommendation dismissed', 'Recorded in the audit log with your reason.');
			const params = new URLSearchParams(page.url.searchParams);
			params.delete('rec');
			await goto(`?${params}`, { replaceState: true, noScroll: true });
			session.touch();
		} catch (error) {
			notify.error('Could not dismiss', error);
			throw error;
		}
	}

	// --- Proposals --------------------------------------------------------------------------------
	const LIMIT = 50;
	let proposalStatus = $state('PENDING_APPROVAL');
	let proposalFacility = $state('');
	let offset = $state(0);
	const proposalStatuses = $derived(
		proposalStatus === 'CLOSED' ? ['REJECTED', 'CANCELLED'] : proposalStatus === 'ALL' ? [] : [proposalStatus]
	);
	const proposals = new Resource(() =>
		api.get<Page<Proposal>>('/transfers', { status: proposalStatuses, facility_id: proposalFacility || undefined, limit: LIMIT, offset })
	);
	$effect(() => {
		void session.revision;
		if (view === 'proposals') void proposals.load();
	});

	const modeLabel = (m: string | null) => (m === 'WASTAGE_PREVENTION' ? 'Wastage prevention' : 'Shortage');
</script>

<svelte:head><title>Redistribution · MedFlux</title></svelte:head>

<PageHeader
	eyebrow="Module C · constrained redistribution"
	title="Redistribution"
	description="The engine pairs facilities facing a shortage with donors holding surplus, and moves stock that would otherwise expire to facilities that will use it. It only proposes: every transfer needs approval and a recorded completion."
>
	{#snippet actions()}
		{#if session.can(PERMISSIONS.INTELLIGENCE_RUN)}
			<button type="button" class="btn btn-primary" onclick={runEngine} disabled={running}><Play size={14} /> {running ? 'Running…' : 'Run redistribution engine'}</button>
		{/if}
	{/snippet}
</PageHeader>

<section class="panel mb-5" class:refreshing={latest.refreshing}>
	{#if latest.initialLoading}
		<Loading compact />
	{:else if latest.error && latest.data === undefined}
		<div class="p-4"><ErrorState message={latest.error} retry={() => latest.load()} /></div>
	{:else if !latest.data}
		<EmptyState compact title="The redistribution engine has not run yet" body="Run it to evaluate every donor–recipient pair against the current forecast." />
	{:else}
		<div class="grid gap-px bg-line sm:grid-cols-3 lg:grid-cols-6">
			{#each [
				{ label: 'Latest run', value: `#${latest.data.id}`, sub: `${fmtDateTime(latest.data.created_at)} · ${fmtInt(latest.data.duration_ms)} ms` },
				{ label: 'Pairs evaluated', value: fmtInt(summary.pairs_evaluated ?? 0), sub: `${fmtInt(summary.recipients_considered ?? 0)} recipients considered` },
				{ label: 'Recommendations', value: fmtInt(summary.recommendations ?? 0), sub: `${fmtInt(summary.by_mode?.SHORTAGE ?? 0)} shortage · ${fmtInt(summary.by_mode?.WASTAGE_PREVENTION ?? 0)} wastage` },
				{ label: 'Units proposed', value: fmtInt(summary.units_proposed ?? 0), sub: 'across all recommendations' },
				{ label: 'Wastage avoided', value: fmtInt(summary.wastage_avoided_units ?? 0), sub: 'units, if all are approved' },
				{ label: 'Not resolvable by transfer', value: fmtInt(summary.unresolved_shortages?.length ?? 0), sub: 'shortages → procurement' }
			] as item (item.label)}
				<div class="bg-panel px-4 py-3">
					<p class="text-xs text-ink-2">{item.label}</p>
					<p class="mt-0.5 text-lg leading-tight font-semibold tnum">{item.value}</p>
					<p class="text-xs text-ink-2">{item.sub}</p>
				</div>
			{/each}
		</div>
		<p class="border-t border-line px-4 py-2 text-xs text-ink-2">
			Based on forecast run #{latest.data.forecast_run_id} as of {fmtDate(latest.data.as_of_date)} · simulated data.
		</p>
	{/if}
</section>

<div class="mb-4">
	<Segmented
		label="View"
		value={view}
		onchange={setView}
		items={[
			{ value: 'recommendations', label: 'Open recommendations', count: recs.data?.total },
			{ value: 'proposals', label: 'Transfer proposals' },
			{ value: 'unresolved', label: 'Shortages without a donor', count: summary.unresolved_shortages?.length }
		]}
	/>
</div>

{#if view === 'recommendations'}
	<div class="mb-3 flex flex-wrap items-end gap-3">
		<SelectField
			class="w-48"
			label="Purpose"
			bind:value={mode}
			items={[
				{ value: '', label: 'All purposes' },
				{ value: 'SHORTAGE', label: 'Shortage' },
				{ value: 'WASTAGE_PREVENTION', label: 'Wastage prevention' }
			]}
		/>
		<SelectField class="w-60" label="Facility (either end)" bind:value={recFacility} items={facilityItems} />
	</div>

	{#if recs.initialLoading}
		<Loading />
	{:else if recs.error && !recs.data}
		<ErrorState message={recs.error} retry={() => recs.load()} />
	{:else if recs.data}
		{#if recs.data.items.length === 0}
			<section class="panel">
				<EmptyState title="No open transfer recommendations" body="Run the engine after new stock or consumption data, or review proposals already created." />
			</section>
		{:else}
			<div class="grid items-start gap-5 xl:grid-cols-[380px_minmax(0,1fr)]">
				<section class="panel xl:sticky xl:top-4" class:refreshing={recs.refreshing}>
					<header class="panel-head"><h2 class="panel-title">{fmtInt(recs.data.total)} open, ranked by priority and objective gain</h2></header>
					<ul class="max-h-[70vh] divide-y divide-line overflow-y-auto">
						{#each recs.data.items as item (item.id)}
							<li>
								<button
									type="button"
									class="block w-full px-4 py-3 text-left hover:bg-sage-50 {item.id === selectedId ? 'bg-sage-50 shadow-[inset_3px_0_0_var(--color-sage-700)]' : ''}"
									aria-current={item.id === selectedId}
									onclick={() => selectRec(item.id)}
								>
									<span class="flex items-center gap-2">
										<RiskBadge level={item.priority} size="sm" />
										<span class="chip">{modeLabel(item.mode)}</span>
										<span class="ml-auto text-sm font-semibold tnum">{fmtInt(item.quantity)}</span>
									</span>
									<span class="mt-1 block text-sm font-semibold">{item.medicine.name}</span>
									<span class="mt-0.5 flex items-center gap-1 text-xs text-ink-2">
										{item.source_facility?.name}
										<ArrowRight size={11} />
										{item.facility.name}
									</span>
								</button>
							</li>
						{/each}
					</ul>
				</section>

				<section class="panel" class:refreshing={rec.refreshing}>
					{#if rec.data && rec.data.id === selectedId}
						{@const r = rec.data}
						<header class="panel-head flex-wrap gap-y-2">
							<div class="min-w-0">
								<p class="eyebrow">Recommendation #{r.id} · {modeLabel(r.mode)} · score {fmtNum(r.score, 1)}</p>
								<h2 class="mt-0.5 text-base font-semibold">{fmtInt(r.quantity)} {r.medicine.unit} of {r.medicine.name}</h2>
								<p class="mt-0.5 flex flex-wrap items-center gap-1 text-sm text-ink-2">
									{r.source_facility?.name} <ArrowRight size={13} /> {r.facility.name}
								</p>
							</div>
							<div class="flex flex-wrap gap-2">
								{#if canPropose && r.status === 'OPEN'}
									<button type="button" class="btn btn-primary" onclick={() => (proposeOpen = true)}><ArrowLeftRight size={14} /> Create proposal</button>
									<button type="button" class="btn btn-ghost" onclick={() => (dismissOpen = true)}><X size={14} /> Dismiss</button>
								{/if}
							</div>
						</header>
						<div class="panel-body space-y-5">
							<p class="rounded border border-line bg-sunken/60 px-3 py-2.5 text-sm">{r.explanation}</p>
							<div class="flex flex-wrap gap-2">
								<a class="btn btn-sm" href="/decisions?recommendation={r.id}"><Sparkles size={13} /> Decision brief</a>
								<a class="btn btn-sm" href="/simulator?facility={r.facility.id}&medicine={r.medicine.id}{r.source_facility ? `&donor=${r.source_facility.id}` : ''}"
									><FlaskConical size={13} /> Simulate alternatives</a
								>
							</div>
							{#if r.evidence?.candidate}
								<TransferEvidence candidate={r.evidence.candidate} unit={r.medicine.unit} recipientName={r.facility.name} donorName={r.source_facility?.name ?? 'Donor'} />
							{/if}

							{#if r.evidence?.alternatives?.length || r.evidence?.rejected?.length}
								<section>
									<h3 class="panel-title mb-2">Other donors considered</h3>
									<div class="table-wrap rounded border border-line">
										<table class="table">
											<thead><tr><th scope="col">Donor</th><th scope="col">Result</th><th scope="col" class="num">Quantity</th><th scope="col">Binding / reason</th><th scope="col" class="num">Transit</th><th scope="col" class="num">Gain</th></tr></thead>
											<tbody>
												{#each [...(r.evidence.alternatives ?? []), ...(r.evidence.rejected ?? [])] as alt (alt.donor_id)}
													<tr>
														<td>{alt.facility_name}</td>
														<td>
															<div class="flex flex-col items-start gap-1">
																{#if alt.feasible}<span class="chip">Feasible, lower gain</span>{:else}<span class="chip">Rejected</span>{/if}
																<LegalityBadge mode={alt.legality_mode} />
															</div>
														</td>
														<td class="num">{alt.feasible ? fmtInt(alt.quantity) : '—'}</td>
														<td class="max-w-sm text-xs text-ink-2">{alt.feasible ? alt.binding_constraint.replace(/_/g, ' ') : alt.rejection_reasons.join(' ')}</td>
														<td class="num">{alt.transit_days ?? '—'} d</td>
														<td class="num">{alt.improvement !== null ? fmtNum(alt.improvement, 1) : '—'}</td>
													</tr>
												{/each}
											</tbody>
										</table>
									</div>
								</section>
							{/if}
							{#if r.evidence?.provenance}
								<p class="text-xs text-ink-2">
									Forecast run #{r.evidence.provenance.forecast_run_id} · redistribution run #{r.evidence.provenance.recommendation_run_id} · as of {fmtDate(r.evidence.provenance.as_of)}.
									Re-validated against current stock when a proposal is created and again at approval.
								</p>
							{/if}
						</div>

						<ProposeTransferDialog
							bind:open={proposeOpen}
							recommendationId={r.id}
							source={r.source_facility ?? { id: 0, name: 'Donor' }}
							destination={r.facility}
							medicine={r.medicine}
							suggestedQuantity={r.quantity}
							context={r.mode === 'WASTAGE_PREVENTION' ? 'Wastage prevention: the donor batches would expire unused.' : 'Shortage: the recipient is projected to run out.'}
						/>
						<ReasonDialog
							bind:open={dismissOpen}
							title="Dismiss recommendation"
							description="The recommendation closes without a transfer. The next engine run may raise it again if the situation persists."
							confirmLabel="Dismiss"
							danger
							onconfirm={dismiss}
						/>
					{:else if rec.error}
						<div class="p-4"><ErrorState message={rec.error} retry={() => rec.load()} /></div>
					{:else}
						<Loading />
					{/if}
				</section>
			</div>
		{/if}
	{/if}
{:else if view === 'proposals'}
	<div class="mb-3 flex flex-wrap items-end gap-3">
		<Segmented
			label="Status"
			bind:value={proposalStatus}
			onchange={() => (offset = 0)}
			items={[
				{ value: 'PENDING_APPROVAL', label: 'Awaiting approval' },
				{ value: 'APPROVED', label: 'Approved · in transit' },
				{ value: 'COMPLETED', label: 'Completed' },
				{ value: 'CLOSED', label: 'Rejected or cancelled' },
				{ value: 'ALL', label: 'All' }
			]}
		/>
		<SelectField class="w-60" label="Facility (either end)" bind:value={proposalFacility} onchange={() => (offset = 0)} items={facilityItems} />
	</div>
	<section class="panel">
		{#if proposals.initialLoading}
			<Loading />
		{:else if proposals.error && !proposals.data}
			<div class="p-4"><ErrorState message={proposals.error} retry={() => proposals.load()} /></div>
		{:else if proposals.data}
			{#if proposals.data.items.length === 0}
				<EmptyState title="No proposals with this status" body="Proposals are created from recommendations or from the expiry view." />
			{:else}
				<div class="table-wrap" class:refreshing={proposals.refreshing}>
					<table class="table">
						<thead>
							<tr><th scope="col">Proposal</th><th scope="col">Medicine</th><th scope="col">Route</th><th scope="col" class="num">Quantity</th><th scope="col">Purpose</th><th scope="col">Legality</th><th scope="col">Status</th><th scope="col" class="num">Arrival</th><th scope="col">Created</th></tr>
						</thead>
						<tbody>
							{#each proposals.data.items as p (p.id)}
								<tr class="row-link" onclick={() => goto(`/redistribution/${p.id}`)}>
									<td><a class="font-semibold hover:underline" href="/redistribution/{p.id}" onclick={(e) => e.stopPropagation()}>{p.proposal_no}</a></td>
									<td>{p.medicine.name}</td>
									<td class="text-xs text-ink-2">{p.source_facility.name} → {p.destination_facility.name}</td>
									<td class="num font-semibold">{fmtInt(p.quantity)} <span class="text-xs font-normal text-ink-2">{p.medicine.unit}</span></td>
									<td>{modeLabel(p.mode)}</td>
									<td><LegalityBadge mode={p.legality_mode} /></td>
									<td><StatusBadge status={p.status} /></td>
									<td class="num">{p.expected_arrival_date ? fmtDate(p.expected_arrival_date) : p.transit_days !== null ? `${p.transit_days} d transit` : '—'}</td>
									<td class="text-xs text-ink-2">{fmtDateTime(p.created_at)}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
				<Pagination total={proposals.data.total} limit={LIMIT} {offset} onchange={(o) => (offset = o)} />
			{/if}
		{/if}
	</section>
{:else}
	<section class="panel">
		<header class="panel-head">
			<div>
				<h2 class="panel-title">At-risk series no donor can safely cover</h2>
				<p class="panel-sub mt-0.5">Every candidate donor failed a constraint. These are handled by procurement, which already nets out any transfer.</p>
			</div>
			<a class="btn btn-sm" href="/procurement"><ShoppingCart size={13} /> Procurement</a>
		</header>
		{#if !summary.unresolved_shortages?.length}
			<EmptyState compact title="None in the latest run" body="Every high-risk shortage has at least one feasible donor, or there are no high-risk shortages." />
		{:else}
			<div class="table-wrap">
				<table class="table">
					<thead><tr><th scope="col">Medicine</th><th scope="col">Facility</th><th scope="col">Risk</th><th scope="col" class="num">Stock-out in</th><th scope="col" class="num">Donors evaluated</th><th scope="col">Why no donor qualified</th></tr></thead>
					<tbody>
						{#each summary.unresolved_shortages as u (`${u.facility_id}-${u.medicine_id}`)}
							<tr>
								<td class="font-semibold">{u.medicine_name}</td>
								<td class="muted">{u.facility_name}</td>
								<td><RiskBadge level={u.risk} /></td>
								<td class="num">{fmtDays(u.days_until_stockout)}</td>
								<td class="num">{fmtInt(u.donors_evaluated)}</td>
								<td class="max-w-md text-xs text-ink-2">{[...new Set(u.reasons)].slice(0, 3).join(' ')}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{/if}
	</section>
{/if}
