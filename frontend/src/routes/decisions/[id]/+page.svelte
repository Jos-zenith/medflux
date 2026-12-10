<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { ArrowLeft, ArrowRight, Bot, RefreshCw, Scale, ShieldCheck, UserCheck } from '@lucide/svelte';
	import { api } from '$lib/api/client';
	import { Resource } from '$lib/api/resource.svelte';
	import type { Brief, NarrationStatus, Recommendation } from '$lib/api/types';
	import Checks from '$lib/components/Checks.svelte';
	import ConfidenceBadge from '$lib/components/ConfidenceBadge.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import GeneratorTag from '$lib/components/GeneratorTag.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import RiskBadge from '$lib/components/RiskBadge.svelte';
	import SimulatedTag from '$lib/components/SimulatedTag.svelte';
	import { fmtDate, fmtDateTime, fmtInt, fmtNum, fmtPct, fmtValue } from '$lib/format';
	import { PERMISSIONS, session } from '$lib/session.svelte';
	import { notify } from '$lib/toast';

	const id = $derived(Number(page.params.id));
	const brief = new Resource(() => api.get<Brief>(`/decisions/briefs/${id}`));
	$effect(() => {
		void id;
		void session.revision;
		void brief.load();
	});

	const b = $derived(brief.data);
	const c = $derived(b?.content ?? null);
	const unit = $derived(b?.medicine.unit ?? 'units');

	// The recommendation this brief explains decides where "Open the recommendation" goes.
	const source = new Resource(() =>
		b?.recommendation_id ? api.get<Recommendation>(`/recommendations/${b.recommendation_id}`) : Promise.resolve(undefined)
	);
	$effect(() => {
		void b?.recommendation_id;
		void source.load();
	});
	const sourceHref = $derived(
		!b?.recommendation_id ? null : source.data?.type === 'PROCUREMENT' ? `/procurement/${b.recommendation_id}` : `/redistribution?rec=${b.recommendation_id}`
	);
	const sourceLabel = $derived(source.data?.type === 'PROCUREMENT' ? 'Open the order recommendation' : 'Open the transfer recommendation');

	// --- Regenerate (re-runs every engine against current stock) ---------------------------------
	const narration = new Resource(() => api.get<NarrationStatus>('/decisions/narration'));
	$effect(() => {
		void narration.load();
	});
	const canGenerate = $derived(session.can(PERMISSIONS.INTELLIGENCE_RUN));
	let regenerating = $state(false);
	async function regenerate(narrate: boolean) {
		if (!b) return;
		regenerating = true;
		try {
			const body = b.recommendation_id ? { recommendation_id: b.recommendation_id } : { facility_id: b.facility.id, medicine_id: b.medicine.id };
			const next = await api.post<Brief>('/decisions/briefs', { ...body, narrate });
			notify.success('New brief generated', 'It was built from current stock and forecasts. The earlier brief is kept unchanged.');
			session.touch();
			await goto(`/decisions/${next.id}`);
		} catch (error) {
			notify.error('Could not regenerate the brief', error);
		} finally {
			regenerating = false;
		}
	}

	const llmMessage = $derived.by(() => {
		const llm = c?.llm;
		if (!llm) return null;
		switch (llm.status) {
			case 'ACCEPTED':
				return `The wording was rewritten by ${llm.served_model ?? llm.model ?? 'a language model'}. A guard checked that no number was added or changed before it was accepted.`;
			case 'REJECTED_BY_GUARD':
				return `The AI rewrite was discarded because it introduced or changed a number${llm.violations.length ? ` (${llm.violations.join('; ')})` : ''}. This is the deterministic brief.`;
			case 'DISABLED':
				return 'AI narration was requested but is not enabled on this server. This is the deterministic brief.';
			default:
				return `The AI rewrite was not used${llm.error ? `: ${llm.error}` : ''}. This is the deterministic brief.`;
		}
	});
	const passedChecks = $derived(c?.transfer?.checks.filter((k) => k.passed).length ?? 0);
</script>

<svelte:head><title>{b ? b.headline : 'Decision brief'} · MedFlux</title></svelte:head>

<a href="/decisions" class="mb-3 inline-flex items-center gap-1 text-xs font-semibold text-ink-2 hover:text-ink"><ArrowLeft size={13} /> Decision briefs</a>

{#if brief.initialLoading}
	<Loading />
{:else if brief.error && !b}
	<ErrorState message={brief.error} retry={() => brief.load()} title="Could not load this brief" />
{:else if b && !c}
	<ErrorState message="This brief has no stored content." title="Brief unavailable" />
{:else if b && c}
	<PageHeader eyebrow="Decision brief #{b.id} · generated {fmtDateTime(b.created_at)}" title={c.headline}>
		{#snippet meta()}
			<p class="mt-2 flex flex-wrap items-center gap-2 text-sm text-ink-2">
				<RiskBadge level={c.risk.level} label="{c.risk.level.charAt(0) + c.risk.level.slice(1).toLowerCase()} risk" />
				<ConfidenceBadge level={b.confidence} />
				<GeneratorTag generator={b.generator} model={b.model} />
				<SimulatedTag />
				<span>{b.medicine.name} · {b.facility.name} · as of {fmtDate(c.as_of)}</span>
			</p>
		{/snippet}
		{#snippet actions()}
			{#if sourceHref}
				<a class="btn btn-primary" href={sourceHref}>{sourceLabel} <ArrowRight size={14} /></a>
			{/if}
			{#if canGenerate}
				<button type="button" class="btn" onclick={() => regenerate(false)} disabled={regenerating}><RefreshCw size={14} /> {regenerating ? 'Generating…' : 'Regenerate'}</button>
				{#if narration.data?.enabled}
					<button type="button" class="btn" onclick={() => regenerate(true)} disabled={regenerating}><Bot size={14} /> Regenerate with AI wording</button>
				{/if}
			{/if}
		{/snippet}
	</PageHeader>

	<div class="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]" class:refreshing={brief.refreshing}>
		<div class="space-y-5">
			<section class="panel">
				<header class="panel-head"><h2 class="panel-title">What is happening</h2></header>
				<div class="panel-body space-y-3 text-sm">
					<p>{c.situation}</p>
					<p class="text-ink-2">{c.risk.statement}</p>
				</div>
			</section>

			<section class="panel">
				<header class="panel-head"><h2 class="panel-title">Recommended action</h2></header>
				<div class="bg-sage-50 px-4 py-3 text-sm">
					<p class="font-semibold">{c.recommended_action}</p>
					<p class="mt-2 text-ink-2">{c.expected_outcome}</p>
				</div>
				<div class="flex items-start gap-2 border-t border-line px-4 py-3 text-sm">
					<UserCheck size={16} class="mt-0.5 shrink-0 text-sage-700" />
					<div>
						<p class="font-semibold">{c.approval.requires_approval ? 'A person must approve this' : 'No approval needed'}</p>
						<p class="text-ink-2">{c.approval.statement}{c.approval.approver_roles.length ? ` Approver: ${c.approval.approver_roles.join(', ')}.` : ''}</p>
					</div>
				</div>
			</section>

			<section class="panel">
				<header class="panel-head"><h2 class="panel-title">Evidence</h2></header>
				<ul class="divide-y divide-line text-sm">
					{#each c.evidence as line, i (i)}
						<li class="px-4 py-2.5">{line}</li>
					{/each}
				</ul>
				{#if c.opportunity}
					<p class="border-t border-line px-4 py-3 text-sm"><span class="font-semibold">Opportunity.</span> {c.opportunity}</p>
				{/if}
			</section>

			{#if c.transfer}
				{@const t = c.transfer}
				<section class="panel">
					<header class="panel-head">
						<div>
							<h2 class="panel-title flex items-center gap-1.5"><ShieldCheck size={16} class="text-sage-700" /> Why this transfer is allowed</h2>
							<p class="panel-sub mt-0.5">
								{fmtInt(t.quantity)} {unit} from {t.donor_name} to {t.recipient_name} · {passedChecks} of {t.checks.length} constraints passed
							</p>
						</div>
					</header>
					<div class="panel-body">
						<Checks checks={t.checks} />
						{#if t.arrival_date}
							<p class="mt-3 text-xs text-ink-2">
								Arrives {fmtDate(t.arrival_date)}{t.transit_days != null ? ` after ${t.transit_days} day(s) in transit` : ''}{t.transport_cost != null ? ` · transport cost ${fmtValue(t.transport_cost)}` : ''}.
								The ownership check comes first: stock moves routinely only between facilities under the same legal entity.
							</p>
						{/if}
					</div>
				</section>
			{/if}

			{#if c.counterfactual.length}
				<section class="panel">
					<header class="panel-head">
						<div>
							<h2 class="panel-title flex items-center gap-1.5"><Scale size={16} class="text-ink-2" /> What happens under each option</h2>
							<p class="panel-sub mt-0.5">Simulated over {c.counterfactual[0].horizon_days} days from the same forecast.</p>
						</div>
					</header>
					<div class="table-wrap">
						<table class="table">
							<thead><tr><th scope="col">Option</th><th scope="col" class="num">Unmet demand ({unit})</th><th scope="col">Stock-out risk</th><th scope="col" class="num">Projected wastage ({unit})</th></tr></thead>
							<tbody>
								{#each c.counterfactual as s (s.key)}
									<tr>
										<td class="font-semibold">{s.label}</td>
										<td class="num">{fmtNum(s.unmet_demand_units, 1)}</td>
										<td><RiskBadge level={s.risk} size="sm" /></td>
										<td class="num">{fmtNum(s.projected_wastage_units, 1)}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				</section>
			{/if}
		</div>

		<aside class="space-y-5">
			<section class="panel">
				<header class="panel-head"><h2 class="panel-title">Confidence</h2></header>
				<div class="panel-body space-y-2 text-sm">
					<p class="tnum"><strong>{fmtPct(c.confidence.score)}</strong> · {c.confidence.level.toLowerCase()}</p>
					<p class="text-xs text-ink-2">Confidence in the inputs and the forecast for this series. It is not a measured accuracy figure.</p>
					{#if c.confidence.factors.length}
						<ul class="space-y-1.5 text-xs">
							{#each c.confidence.factors as f (f.factor)}
								{@const pts = Math.round(f.impact * 100)}
								<li>
									<span class="font-semibold tnum">{pts === 0 ? 'No change' : `${pts > 0 ? '+' : '−'}${Math.abs(pts)} pts`}</span>
									{f.detail}
								</li>
							{/each}
						</ul>
					{:else}
						<p class="text-xs text-ink-2">No factors reduced the score.</p>
					{/if}
				</div>
			</section>

			<section class="panel">
				<header class="panel-head"><h2 class="panel-title">Supporting calculations</h2></header>
				<ul class="divide-y divide-line text-sm">
					{#each c.supporting_calculations as calc (calc.label)}
						<li class="px-4 py-2.5">
							<div class="flex items-baseline justify-between gap-3">
								<span class="font-semibold">{calc.label}</span>
								<span class="tnum">{calc.value}</span>
							</div>
							<p class="mt-0.5 text-xs text-ink-2">{calc.formula}</p>
						</li>
					{/each}
				</ul>
			</section>

			<section class="panel">
				<header class="panel-head"><h2 class="panel-title">How this brief was written</h2></header>
				<div class="panel-body space-y-2 text-sm">
					<p><GeneratorTag generator={b.generator} model={b.model} /></p>
					<p class="text-xs text-ink-2">
						{#if c.narrative_source === 'LLM'}
							Numbers come from the deterministic engines; only the wording was rewritten.
						{:else}
							Written by deterministic rules from the engines’ own calculations. No language model was involved.
						{/if}
					</p>
					{#if llmMessage}<p class="text-xs">{llmMessage}</p>{/if}
					{#if c.plain_summary}
						<div class="rounded border border-line bg-sunken px-3 py-2 text-xs">
							<p class="font-semibold">Plain-language summary (AI-written)</p>
							<p class="mt-1">{c.plain_summary}</p>
						</div>
					{/if}
					{#if c.deterministic_narrative}
						<details class="text-xs">
							<summary class="cursor-pointer font-semibold">Show the deterministic original</summary>
							<dl class="mt-2 space-y-2">
								{#each Object.entries(c.deterministic_narrative) as [field, text] (field)}
									<div><dt class="font-semibold text-ink-2">{field.replaceAll('_', ' ')}</dt><dd>{text}</dd></div>
								{/each}
							</dl>
						</details>
					{/if}
				</div>
			</section>

			<p class="px-1 text-xs text-ink-2">{c.disclaimer}</p>
		</aside>
	</div>
{/if}
