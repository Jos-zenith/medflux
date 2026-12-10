<script lang="ts">
	import { goto } from '$app/navigation';
	import { Pencil, Scale, Snowflake } from '@lucide/svelte';
	import { api } from '$lib/api/client';
	import { clearLookups } from '$lib/api/lookups';
	import { Resource } from '$lib/api/resource.svelte';
	import type { FacilitySummary, LegalEntityWithFacilities } from '$lib/api/types';
	import RiskBar from '$lib/charts/RiskBar.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import Modal from '$lib/components/Modal.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import SelectField from '$lib/components/SelectField.svelte';
	import { sentenceCase } from '$lib/format';
	import { PERMISSIONS, session } from '$lib/session.svelte';
	import { notify } from '$lib/toast';

	const list = new Resource(() => api.get<FacilitySummary[]>('/facilities'));
	$effect(() => {
		void session.revision;
		void list.load();
	});

	// Who owns each facility decides which transfers are legal, so the owner is editable here (and audited).
	const entities = new Resource(() => api.get<LegalEntityWithFacilities[]>('/legal-entities'));
	$effect(() => {
		void session.revision;
		void entities.load();
	});
	const entityItems = $derived((entities.data ?? []).map((e) => ({ value: String(e.id), label: e.name })));

	let editing = $state<FacilitySummary | null>(null);
	let editOpen = $state(false);
	let form = $state({ name: '', region: '', address: '', has_cold_chain: true, is_active: true, legal_entity_id: '' });
	let saving = $state(false);

	function edit(facility: FacilitySummary) {
		editing = facility;
		form = {
			name: facility.name,
			region: facility.region,
			address: facility.address,
			has_cold_chain: facility.has_cold_chain,
			is_active: facility.is_active,
			legal_entity_id: facility.legal_entity_id ? String(facility.legal_entity_id) : ''
		};
		editOpen = true;
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (!editing) return;
		saving = true;
		try {
			const { legal_entity_id, ...rest } = form;
			const ownerChanged = legal_entity_id !== '' && legal_entity_id !== String(editing.legal_entity_id ?? '');
			await api.patch(`/facilities/${editing.id}`, ownerChanged ? { ...rest, legal_entity_id: Number(legal_entity_id) } : rest);
			notify.success('Facility updated', ownerChanged ? `${form.name} · owner changed, so transfer legality is re-checked on the next run` : form.name);
			editOpen = false;
			clearLookups();
			session.touch();
		} catch (error) {
			notify.error('Could not update facility', error);
		} finally {
			saving = false;
		}
	}
</script>

<svelte:head><title>Facilities · MedFlux</title></svelte:head>

<PageHeader
	eyebrow="Network"
	title="Facility directory"
	description="The ten simulated facilities in the network, with their current stock-out risk profile. Open a facility for its own dashboard."
/>

{#if list.initialLoading}
	<Loading />
{:else if list.error && !list.data}
	<ErrorState message={list.error} retry={() => list.load()} />
{:else if list.data}
	<div class="grid gap-4 md:grid-cols-2 xl:grid-cols-3" class:refreshing={list.refreshing}>
		{#each list.data as facility (facility.id)}
			<article class="panel flex flex-col">
				<header class="flex items-start justify-between gap-3 px-4 pt-4">
					<div class="min-w-0">
						<p class="code">{facility.code} · {sentenceCase(facility.type)}</p>
						<h2 class="mt-0.5 text-base font-semibold">
							<a href="/facilities/{facility.id}" class="hover:underline">{facility.name}</a>
						</h2>
						<p class="text-xs text-ink-2">{facility.region} region · {facility.address}</p>
						<p class="mt-1 flex items-center gap-1 text-xs {facility.legal_entity_name ? 'text-ink-2' : 'text-risk-critical-ink'}">
							<Scale size={12} class="shrink-0" />
							{#if facility.legal_entity_name}
								Owned by {facility.legal_entity_name}
							{:else}
								Owner not recorded: transfers are blocked
							{/if}
						</p>
					</div>
					<div class="flex shrink-0 items-center gap-1">
						{#if facility.has_cold_chain}
							<span class="chip" title="Cold-chain storage available"><Snowflake size={11} /> Cold chain</span>
						{/if}
						{#if !facility.is_active}<span class="chip">Inactive</span>{/if}
					</div>
				</header>
				<div class="flex-1 px-4 py-3">
					<RiskBar counts={facility.risk_counts} />
					<p class="mt-2 text-xs text-ink-2">
						{facility.series} stocked medicines · {facility.below_safety_stock} below safety stock
					</p>
				</div>
				<footer class="flex items-center justify-between border-t border-line px-4 py-2.5">
					<button type="button" class="link text-xs" onclick={() => goto(`/facilities/${facility.id}`)}>Facility dashboard →</button>
					{#if session.can(PERMISSIONS.FACILITY_MANAGE)}
						<button type="button" class="btn btn-ghost btn-sm" onclick={() => edit(facility)}><Pencil size={13} /> Edit</button>
					{/if}
				</footer>
			</article>
		{/each}
	</div>
{/if}

<Modal bind:open={editOpen} title="Edit facility" description={editing?.code} size="sm">
	<form id="facility-form" class="space-y-3" onsubmit={save}>
		<div class="field">
			<label class="label" for="f-name">Name</label>
			<input id="f-name" class="input" bind:value={form.name} minlength="3" required />
		</div>
		<div class="field">
			<label class="label" for="f-region">Region</label>
			<input id="f-region" class="input" bind:value={form.region} minlength="2" required />
		</div>
		<div class="field">
			<label class="label" for="f-address">Address</label>
			<input id="f-address" class="input" bind:value={form.address} />
		</div>
		<div>
			<SelectField items={entityItems} bind:value={form.legal_entity_id} label="Legal entity (owner)" placeholder="Choose the owning entity" />
			<p class="hint mt-1">Stock moves routinely only between facilities under the same legal entity. Changing the owner is written to the audit log and applies from the next legality check, including when a pending transfer is approved.</p>
		</div>
		<label class="flex items-center gap-2 text-sm"><input type="checkbox" class="check" bind:checked={form.has_cold_chain} /> Cold-chain storage available</label>
		<label class="flex items-center gap-2 text-sm"><input type="checkbox" class="check" bind:checked={form.is_active} /> Active in the network</label>
		<p class="hint">Changes are recorded in the audit log. Cold-chain capability affects which transfers pass the storage constraint.</p>
	</form>
	{#snippet footer()}
		<button type="button" class="btn btn-ghost" onclick={() => (editOpen = false)}>Cancel</button>
		<button type="submit" form="facility-form" class="btn btn-primary" disabled={saving}>{saving ? 'Saving…' : 'Save changes'}</button>
	{/snippet}
</Modal>
