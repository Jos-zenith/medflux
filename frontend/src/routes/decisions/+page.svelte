<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { ArrowRight, Info, Sparkles } from '@lucide/svelte';
	import { api } from '$lib/api/client';
	import { getFacilities, getMedicines } from '$lib/api/lookups';
	import { Resource } from '$lib/api/resource.svelte';
	import type { Brief, FacilitySummary, Medicine, NarrationStatus, Page, Recommendation } from '$lib/api/types';
	import ComboField from '$lib/components/ComboField.svelte';
	import ConfidenceBadge from '$lib/components/ConfidenceBadge.svelte';
	import EmptyState from '$lib/components/EmptyState.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import GeneratorTag from '$lib/components/GeneratorTag.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Pagination from '$lib/components/Pagination.svelte';
	import SelectField from '$lib/components/SelectField.svelte';
	import SimulatedTag from '$lib/components/SimulatedTag.svelte';
	import { fmtDateTime } from '$lib/format';
	import { PERMISSIONS, session } from '$lib/session.svelte';
	import { notify } from '$lib/toast';

	const LIMIT = 25;

	// --- Deep links -------------------------------------------------------------------------------
	//   ?brief=ID           open one brief
	//   ?recommendation=ID  generate (or find) the brief for a transfer or procurement recommendation
	//   ?facility=&medicine= generate (or find) the brief for one stock series
	const briefParam = $derived(Number(page.url.searchParams.get('brief')) || null);
	const recParam = $derived(Number(page.url.searchParams.get('recommendation')) || null);
	$effect(() => {
		if (briefParam) void goto(`/decisions/${briefParam}`, { replaceState: true });
	});

	const recommendation = new Resource(() =>
		recParam ? api.get<Recommendation>(`/recommendations/${recParam}`) : Promise.resolve(undefined)
	);
	$effect(() => {
		void recParam;
		void recommendation.load();
	});

	let facilities = $state<FacilitySummary[]>([]);
	let medicines = $state<Medicine[]>([]);
	$effect(() => {
		getFacilities().then((list) => (facilities = list)).catch(() => {});
		getMedicines().then((list) => (medicines = list)).catch(() => {});
	});

	// The same series seeds the generator and narrows the list, so an existing brief is found before a new one is made.
	let facility = $state('');
	let medicine = $state('');
	let filterFacility = $state('');
	let filterMedicine = $state('');
	$effect(() => {
		const f = page.url.searchParams.get('facility');
		const m = page.url.searchParams.get('medicine');
		if (f) facility = filterFacility = f;
		if (m) medicine = filterMedicine = m;
	});
	const facilityItems = $derived(facilities.map((f) => ({ value: String(f.id), label: f.name })));
	const medicineItems = $derived(medicines.map((m) => ({ value: String(m.id), label: m.display_name })));
	const facilityFilterItems = $derived([{ value: '', label: 'All facilities' }, ...facilityItems]);
	const medicineFilterItems = $derived([{ value: '', label: 'All medicines' }, ...medicineItems]);

	// --- Optional AI narration --------------------------------------------------------------------
	const narration = new Resource(() => api.get<NarrationStatus>('/decisions/narration'));
	$effect(() => {
		void narration.load();
	});
	let narrate = $state(false);
	const narrationOn = $derived(narration.data?.enabled === true);

	// --- Generate ---------------------------------------------------------------------------------
	const canGenerate = $derived(session.can(PERMISSIONS.INTELLIGENCE_RUN));
	const target = $derived(
		recParam ? { recommendation_id: recParam } : facility && medicine ? { facility_id: Number(facility), medicine_id: Number(medicine) } : null
	);
	let generating = $state(false);
	async function generate() {
		if (!target) return;
		generating = true;
		try {
			const brief = await api.post<Brief>('/decisions/briefs', { ...target, narrate: narrate && narrationOn });
			const aiRejected = brief.content?.llm && brief.content.llm.status !== 'ACCEPTED' && brief.content.llm.status !== 'DISABLED';
			notify.success(
				'Decision brief generated',
				aiRejected ? 'The AI rewrite was not used, so this brief is the deterministic version.' : 'Every number comes from the engines. Nothing moves until a person approves it.'
			);
			session.touch();
			await goto(`/decisions/${brief.id}`);
		} catch (error) {
			notify.error('Could not generate the brief', error);
		} finally {
			generating = false;
		}
	}

	// --- Existing briefs --------------------------------------------------------------------------
	let offset = $state(0);
	const briefs = new Resource(() =>
		api.get<Page<Brief>>('/decisions/briefs', {
			recommendation_id: recParam ?? undefined,
			facility_id: recParam ? undefined : filterFacility || undefined,
			medicine_id: recParam ? undefined : filterMedicine || undefined,
			limit: LIMIT,
			offset
		})
	);
	$effect(() => {
		void session.revision;
		void recParam;
		void filterFacility;
		void filterMedicine;
		void offset;
		if (!briefParam) void briefs.load();
	});
</script>

<svelte:head><title>Decision briefs · MedFlux</title></svelte:head>

<PageHeader
	eyebrow="Act · Decision intelligence"
	title="Decision briefs"
	description="A brief turns the engines’ numbers into a decision a person can approve: what is happening, what to do, the evidence, and what happens if nothing is done. It is written by deterministic rules from the engines’ own calculations."
>
	{#snippet actions()}
		<SimulatedTag />
	{/snippet}
</PageHeader>

<section class="panel mb-5">
	<header class="panel-head">
		<div>
			<h2 class="panel-title">Generate a brief</h2>
			<p class="panel-sub mt-0.5">For a recommendation, or for any facility and medicine pair. Generating a brief never moves stock.</p>
		</div>
	</header>
	<div class="panel-body space-y-4">
		{#if recParam}
			{#if recommendation.initialLoading}
				<Loading compact />
			{:else if recommendation.error && !recommendation.data}
				<ErrorState message={recommendation.error} retry={() => recommendation.load()} title="Could not load this recommendation" />
			{:else if recommendation.data}
				{@const r = recommendation.data}
				<div class="rounded border border-line bg-sunken px-4 py-3 text-sm">
					<p class="text-xs font-semibold text-ink-2">{r.type === 'TRANSFER' ? 'Transfer' : 'Procurement'} recommendation #{r.id} · {r.priority.toLowerCase()} priority</p>
					<p class="mt-0.5 font-semibold">{r.medicine.name} · {r.facility.name}</p>
					<p class="mt-0.5 text-ink-2">{r.title}</p>
					<p class="mt-2 text-xs"><a class="link" href="/decisions">Choose a different facility and medicine instead</a></p>
				</div>
			{/if}
		{:else}
			<div class="grid gap-3 sm:grid-cols-2">
				<ComboField label="Facility" items={facilityItems} bind:value={facility} placeholder="Search facilities…" />
				<ComboField label="Medicine" items={medicineItems} bind:value={medicine} placeholder="Search medicines…" />
			</div>
		{/if}

		<div class="space-y-1.5">
			<label class="flex items-center gap-2 text-sm" class:text-ink-3={!narrationOn}>
				<input type="checkbox" class="check" bind:checked={narrate} disabled={!narrationOn} />
				Also ask an AI model to rephrase the wording
			</label>
			<p class="flex items-start gap-1.5 text-xs text-ink-2">
				<Info size={13} class="mt-0.5 shrink-0" />
				{#if narrationOn}
					The AI only rewrites the text and is labelled “AI-written”. Its output is rejected if it adds or changes any number, and you then get the deterministic brief.
				{:else}
					AI narration is not enabled on this server, so briefs are rule-based. That is the default: the brief is complete and fully traceable without it.
				{/if}
			</p>
		</div>

		<div class="flex flex-wrap items-center gap-3">
			<button type="button" class="btn btn-primary" onclick={generate} disabled={!target || generating || !canGenerate}>
				<Sparkles size={14} /> {generating ? 'Generating…' : 'Generate brief'}
			</button>
			{#if !canGenerate}
				<span class="text-xs text-ink-2">Generating briefs needs the intelligence:run permission. You can still read every brief below.</span>
			{:else if !target}
				<span class="text-xs text-ink-2">Choose a facility and a medicine.</span>
			{/if}
		</div>
	</div>
</section>

<div class="mb-4 flex flex-wrap items-center gap-3">
	{#if recParam}
		<p class="text-sm text-ink-2">
			Briefs already generated for recommendation #{recParam} · <a class="link" href="/decisions">show all briefs</a>
		</p>
	{:else}
		<SelectField class="w-60" items={facilityFilterItems} bind:value={filterFacility} onchange={() => (offset = 0)} label="Filter by facility" />
		<SelectField class="w-72" items={medicineFilterItems} bind:value={filterMedicine} onchange={() => (offset = 0)} label="Filter by medicine" />
	{/if}
</div>

<section class="panel" class:refreshing={briefs.refreshing}>
	{#if briefs.initialLoading}
		<Loading />
	{:else if briefs.error && !briefs.data}
		<div class="p-4"><ErrorState message={briefs.error} retry={() => briefs.load()} /></div>
	{:else if briefs.data && briefs.data.items.length === 0}
		<EmptyState title="No briefs yet" body={recParam ? 'Nothing has been generated for this recommendation. Generate the first brief above.' : 'Generate a brief above, or open one from a recommendation or a stock-out prediction.'} />
	{:else if briefs.data}
		<div class="table-wrap">
			<table class="table">
				<thead>
					<tr>
						<th scope="col">Generated</th>
						<th scope="col">Brief</th>
						<th scope="col">Medicine · Facility</th>
						<th scope="col">Source</th>
						<th scope="col">Written by</th>
						<th scope="col">Confidence</th>
					</tr>
				</thead>
				<tbody>
					{#each briefs.data.items as b (b.id)}
						<tr class="row-link" onclick={() => goto(`/decisions/${b.id}`)} onkeydown={(e) => e.key === 'Enter' && goto(`/decisions/${b.id}`)} tabindex="0">
							<td class="muted tnum">{fmtDateTime(b.created_at)}</td>
							<td class="max-w-md whitespace-normal">
								<a href="/decisions/{b.id}" class="font-semibold hover:underline">{b.headline}</a>
								<p class="text-xs text-ink-2">Brief #{b.id}</p>
							</td>
							<td>
								<p>{b.medicine.name}</p>
								<p class="text-xs text-ink-2">{b.facility.name}</p>
							</td>
							<td class="text-sm">{b.recommendation_id ? `Recommendation #${b.recommendation_id}` : 'Stock series'}</td>
							<td><GeneratorTag generator={b.generator} model={b.model} /></td>
							<td><ConfidenceBadge level={b.confidence} /></td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<Pagination total={briefs.data.total} limit={LIMIT} {offset} onchange={(o) => (offset = o)} />
	{/if}
</section>
<p class="mt-2 flex items-center gap-1 text-xs text-ink-2">
	<ArrowRight size={12} /> Approval happens on the recommendation itself. A brief only explains it.
</p>
