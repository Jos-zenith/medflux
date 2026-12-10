<script lang="ts">
	import { page } from '$app/state';
	import { FlaskConical, Info, Play } from '@lucide/svelte';
	import { api } from '$lib/api/client';
	import { getFacilities, getMedicines } from '$lib/api/lookups';
	import type { FacilitySummary, Medicine, ScenarioOutcome, SimulationOverrides, SimulationResult } from '$lib/api/types';
	import ComboField from '$lib/components/ComboField.svelte';
	import EmptyState from '$lib/components/EmptyState.svelte';
	import LegalityBadge from '$lib/components/LegalityBadge.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import RiskBadge from '$lib/components/RiskBadge.svelte';
	import SimulatedTag from '$lib/components/SimulatedTag.svelte';
	import { fmtDate, fmtInt, fmtNum, fmtValue } from '$lib/format';
	import { PERMISSIONS, session } from '$lib/session.svelte';
	import { notify } from '$lib/toast';

	let facilities = $state<FacilitySummary[]>([]);
	let medicines = $state<Medicine[]>([]);
	$effect(() => {
		getFacilities().then((list) => (facilities = list)).catch(() => {});
		getMedicines().then((list) => (medicines = list)).catch(() => {});
	});

	let facility = $state('');
	let medicine = $state('');
	let donor = $state('');
	// Blank means "use the baseline"; the baseline values are shown as placeholders after the first run.
	let demandMultiplier = $state('');
	let leadTime = $state('');
	let donorStock = $state('');
	let transferQuantity = $state('');

	const facilityItems = $derived(facilities.map((f) => ({ value: String(f.id), label: f.name })));
	const donorItems = $derived(facilityItems.filter((f) => f.value !== facility));
	const medicineItems = $derived(medicines.map((m) => ({ value: String(m.id), label: m.display_name })));

	const canRun = $derived(session.can(PERMISSIONS.SIMULATION_RUN));
	let running = $state(false);
	let result = $state<SimulationResult | null>(null);

	function overrides(): SimulationOverrides | null {
		const out: SimulationOverrides = {};
		const read = (raw: string, key: keyof SimulationOverrides, min: number, label: string): boolean => {
			if (raw.trim() === '') return true;
			const value = Number(raw);
			if (!Number.isFinite(value) || value < min) {
				notify.error('Check the assumptions', `${label} must be a number of at least ${min}.`);
				return false;
			}
			(out as Record<string, number>)[key] = value;
			return true;
		};
		const ok =
			read(demandMultiplier, 'recipient_demand_multiplier', 0.1, 'Demand multiplier') &&
			read(leadTime, 'supplier_lead_time_days', 0, 'Supplier lead time') &&
			read(donorStock, 'donor_usable_stock', 0, 'Donor usable stock') &&
			read(transferQuantity, 'transfer_quantity', 1, 'Transfer quantity');
		return ok ? out : null;
	}

	async function run() {
		if (!facility || !medicine) return;
		const body = overrides();
		if (!body) return;
		running = true;
		try {
			result = await api.post<SimulationResult>('/simulation/evaluate', {
				facility_id: Number(facility),
				medicine_id: Number(medicine),
				donor_facility_id: donor ? Number(donor) : null,
				overrides: body
			});
		} catch (error) {
			notify.error('The simulation could not run', error);
		} finally {
			running = false;
		}
	}

	// Deep link from a stock-out or a recommendation: ?facility=&medicine=&donor= runs once straight away.
	let autoRan = false;
	$effect(() => {
		const f = page.url.searchParams.get('facility');
		const m = page.url.searchParams.get('medicine');
		const d = page.url.searchParams.get('donor');
		if (f && m && !autoRan && canRun) {
			autoRan = true;
			facility = f;
			medicine = m;
			donor = d ?? '';
			void run();
		}
	});

	const baseline = $derived(result?.baseline_values ?? {});
	const unit = $derived(result?.medicine.unit ?? 'units');

	function stockoutText(s: ScenarioOutcome): string {
		const r = s.recipient;
		if (!r.stockout_date) return 'None within the horizon';
		return `${fmtDate(r.stockout_date)}${r.days_until_stockout !== null ? ` (in ${r.days_until_stockout} d)` : ''}`;
	}
</script>

<svelte:head><title>Scenario simulator · MedFlux</title></svelte:head>

<PageHeader
	eyebrow="Evaluate · What-if"
	title="Scenario simulator"
	description="Compare doing nothing, redistributing, buying, or both, for one facility and medicine. Runs on a copy of the network state, so no inventory changes. Redistribution options still have to pass every constraint, including who owns each facility."
>
	{#snippet actions()}
		<SimulatedTag />
	{/snippet}
</PageHeader>

<section class="panel mb-5">
	<header class="panel-head"><h2 class="panel-title">Series and assumptions</h2></header>
	<div class="panel-body space-y-4">
		<div class="grid gap-3 md:grid-cols-3">
			<ComboField label="Facility that may run short" items={facilityItems} bind:value={facility} placeholder="Search facilities…" />
			<ComboField label="Medicine" items={medicineItems} bind:value={medicine} placeholder="Search medicines…" />
			<ComboField label="Donor (optional)" items={donorItems} bind:value={donor} placeholder="Best eligible donor (automatic)" />
		</div>
		<div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
			<div class="field">
				<label class="label" for="sim-demand">Demand multiplier</label>
				<input id="sim-demand" class="input tnum" inputmode="decimal" bind:value={demandMultiplier} placeholder="1.0 (baseline)" />
				<p class="hint">1.5 = demand 50% above forecast.</p>
			</div>
			<div class="field">
				<label class="label" for="sim-lead">Supplier lead time (days)</label>
				<input id="sim-lead" class="input tnum" inputmode="numeric" bind:value={leadTime} placeholder={baseline.supplier_lead_time_days != null ? `${baseline.supplier_lead_time_days} (baseline)` : 'Baseline'} />
			</div>
			<div class="field">
				<label class="label" for="sim-donor-stock">Donor usable stock</label>
				<input id="sim-donor-stock" class="input tnum" inputmode="numeric" bind:value={donorStock} placeholder={baseline.donor_usable_stock != null ? `${fmtInt(baseline.donor_usable_stock)} (baseline)` : 'Baseline'} />
			</div>
			<div class="field">
				<label class="label" for="sim-qty">Transfer quantity cap</label>
				<input id="sim-qty" class="input tnum" inputmode="numeric" bind:value={transferQuantity} placeholder="Engine-sized" />
			</div>
		</div>
		<div class="flex flex-wrap items-center gap-3">
			<button type="button" class="btn btn-primary" onclick={run} disabled={!facility || !medicine || running || !canRun}>
				<Play size={14} /> {running ? 'Simulating…' : 'Run simulation'}
			</button>
			{#if !canRun}
				<span class="text-xs text-ink-2">Running simulations needs the simulation:run permission.</span>
			{:else if !facility || !medicine}
				<span class="text-xs text-ink-2">Choose a facility and a medicine.</span>
			{/if}
		</div>
	</div>
</section>

{#if !result}
	<section class="panel">
		<EmptyState title="No simulation yet" body="Pick a series above. From a stock-out prediction or a transfer recommendation, “Simulate options” opens this page already filled in." />
	</section>
{:else}
	<section class="space-y-4" class:refreshing={running}>
		<div class="flex flex-wrap items-baseline justify-between gap-2">
			<h2 class="text-base font-semibold">
				{result.medicine.name} at {result.recipient_name}
				<span class="text-sm font-normal text-ink-2">
					· {result.donor_name ? `donor ${result.donor_name}${result.donor_auto_selected ? ' (chosen automatically)' : ''}` : 'no eligible donor'} · {result.horizon_days}-day horizon
				</span>
			</h2>
		</div>

		<div class="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
			{#each result.scenarios as s (s.key)}
				<article class="panel flex flex-col" class:ring-2={s.key === result.best_scenario && !s.unavailable} style:--tw-ring-color="var(--color-sage-500)">
					<header class="panel-head">
						<h3 class="panel-title">{s.label}</h3>
						{#if s.key === result.best_scenario && !s.unavailable}<span class="chip">Lowest cost</span>{/if}
					</header>
					{#if s.unavailable}
						<div class="space-y-2 px-4 py-3 text-sm">
							<p class="font-semibold">Not available</p>
							<p class="text-ink-2">{s.reason}</p>
							{#if s.transfer?.legality}
								<LegalityBadge mode={s.transfer.legality.mode} />
								<p class="text-xs text-ink-2">{s.transfer.legality.detail}</p>
							{/if}
						</div>
					{:else}
						<dl class="grid flex-1 grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 px-4 py-3 text-sm">
							<dt class="text-ink-2">Stock-out</dt><dd class="text-right tnum">{stockoutText(s)}</dd>
							<dt class="text-ink-2">Risk</dt><dd class="flex justify-end"><RiskBadge level={s.recipient.risk} size="sm" /></dd>
							<dt class="text-ink-2">Unmet demand</dt><dd class="text-right tnum">{fmtNum(s.recipient.unmet_demand_units, 1)} {unit}</dd>
							<dt class="text-ink-2">Projected wastage</dt><dd class="text-right tnum">{fmtNum(s.recipient.projected_wastage_units, 1)} {unit}</dd>
							{#if s.transfer?.feasible}
								<dt class="text-ink-2">Transfer</dt><dd class="text-right tnum">{fmtInt(s.transfer.quantity)} {unit}</dd>
								<dt class="text-ink-2">Transport</dt><dd class="text-right tnum">{fmtValue(s.transport_cost)}</dd>
							{/if}
							{#if s.donor}
								<dt class="text-ink-2">Donor safety stock</dt>
								<dd class="text-right">{s.donor.safety_stock_respected ? 'Respected' : 'Breached'}</dd>
							{/if}
							{#if s.procurement}
								<dt class="text-ink-2">Order</dt><dd class="text-right tnum">{fmtInt(s.procurement.quantity)} {unit}</dd>
								<dt class="text-ink-2">Arrives</dt><dd class="text-right tnum">{fmtDate(s.procurement.arrival_date)}</dd>
								<dt class="text-ink-2">Spend</dt><dd class="text-right tnum">{fmtValue(s.procurement.spend)}</dd>
							{/if}
						</dl>
						<footer class="border-t border-line px-4 py-2 text-xs text-ink-2">Objective J <span class="tnum font-semibold text-ink">{fmtNum(s.objective, 1)}</span> (lower is better)</footer>
					{/if}
				</article>
			{/each}
		</div>

		<p class="flex items-start gap-1.5 text-xs text-ink-2">
			<Info size={13} class="mt-0.5 shrink-0" />
			<span>{result.note} {result.objective_formula}. Values are notional simulated cost units. A transfer chosen here still needs a person’s approval on the recommendation.</span>
		</p>
		{#if result.best_scenario}
			<p class="flex items-center gap-1.5 text-xs text-ink-2"><FlaskConical size={13} /> Run #{result.forecast_run_id} forecast · evaluated in {result.duration_ms} ms</p>
		{/if}
	</section>
{/if}
