<script lang="ts">
	import { goto } from '$app/navigation';
	import { ArrowRight, ShieldCheck } from '@lucide/svelte';
	import { api, ApiError, newIdempotencyKey } from '$lib/api/client';
	import type { Proposal } from '$lib/api/types';
	import { fmtInt } from '$lib/format';
	import { session } from '$lib/session.svelte';
	import { notify } from '$lib/toast';
	import Modal from './Modal.svelte';

	interface Props {
		open: boolean;
		/** Proposal from an engine recommendation: quantity defaults to the recommended amount. */
		recommendationId?: number | null;
		source: { id: number; name: string };
		destination: { id: number; name: string };
		medicine: { id: number; name: string; unit: string };
		suggestedQuantity: number;
		maxQuantity?: number | null;
		context?: string;
		/** Manual proposals: WASTAGE_PREVENTION measures need as the donor's projected expiry wastage. */
		mode?: 'SHORTAGE' | 'WASTAGE_PREVENTION';
		/** Restrict the donor allocation to one batch (expiry-driven proposals). */
		batchId?: number | null;
	}

	let { open = $bindable(false), recommendationId = null, source, destination, medicine, suggestedQuantity, maxQuantity = null, context, mode = 'SHORTAGE', batchId = null }: Props = $props();

	let quantity = $state(0);
	let notes = $state('');
	let busy = $state(false);
	let error = $state<string | null>(null);
	let key = newIdempotencyKey();

	$effect(() => {
		if (open) {
			quantity = suggestedQuantity;
			notes = '';
			error = null;
			key = newIdempotencyKey();
		}
	});

	const valid = $derived(Number.isInteger(quantity) && quantity > 0 && (maxQuantity === null || quantity <= maxQuantity));

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (!valid || busy) return;
		busy = true;
		error = null;
		try {
			const body = recommendationId
				? { recommendation_id: recommendationId, quantity, notes }
				: {
						source_facility_id: source.id,
						destination_facility_id: destination.id,
						medicine_id: medicine.id,
						quantity,
						notes,
						mode,
						batch_id: batchId ?? undefined
					};
			const proposal = await api.post<Proposal>('/transfers', body, key);
			notify.success(`Proposal ${proposal.proposal_no} created`, 'Awaiting approval by the donor facility. No stock has moved.');
			open = false;
			session.touch();
			await goto(`/redistribution/${proposal.id}`);
		} catch (e) {
			error = e instanceof ApiError ? e.message : 'Could not create the proposal.';
			key = newIdempotencyKey();
		} finally {
			busy = false;
		}
	}
</script>

<Modal bind:open title="Propose transfer" description="Creates a proposal only. Stock moves after approval and a recorded completion." size="md">
	<form id="propose-form" class="space-y-4" onsubmit={submit} novalidate>
		<div class="flex items-center gap-3 rounded border border-line bg-sunken/60 px-3 py-2.5 text-sm">
			<div class="min-w-0">
				<p class="text-xs text-ink-2">From (donor)</p>
				<p class="truncate font-semibold">{source.name}</p>
			</div>
			<ArrowRight size={16} class="shrink-0 text-ink-3" />
			<div class="min-w-0">
				<p class="text-xs text-ink-2">To (recipient)</p>
				<p class="truncate font-semibold">{destination.name}</p>
			</div>
		</div>
		<p class="text-sm"><span class="text-ink-2">Medicine</span> <strong>{medicine.name}</strong></p>
		{#if context}<p class="text-xs text-ink-2">{context}</p>{/if}

		<div class="field">
			<label class="label" for="propose-qty">Quantity ({medicine.unit})</label>
			<input id="propose-qty" class="input w-40 tnum" type="number" min="1" max={maxQuantity ?? undefined} step="1" bind:value={quantity} required />
			<p class="hint">
				Engine-suggested {fmtInt(suggestedQuantity)}{maxQuantity !== null ? ` · at most ${fmtInt(maxQuantity)} (recipient can use before expiry)` : ''}. The
				server re-checks every constraint against current stock.
			</p>
		</div>
		<div class="field">
			<label class="label" for="propose-notes">Notes (optional)</label>
			<textarea id="propose-notes" class="textarea" maxlength="1000" bind:value={notes} placeholder="Context for the approver"></textarea>
		</div>
		{#if error}
			<p class="rounded border border-risk-critical/30 bg-risk-critical-wash px-3 py-2 text-sm text-risk-critical-ink" role="alert">{error}</p>
		{/if}
		<p class="flex items-start gap-1.5 text-xs text-ink-2">
			<ShieldCheck size={13} class="mt-0.5 shrink-0" /> Approval re-validates donor safety stock, recipient need, expiry after transit and cold chain, then reserves the
			donor batches.
		</p>
	</form>
	{#snippet footer()}
		<button type="button" class="btn btn-ghost" onclick={() => (open = false)}>Cancel</button>
		<button type="submit" form="propose-form" class="btn btn-primary" disabled={!valid || busy}>{busy ? 'Creating…' : 'Create proposal'}</button>
	{/snippet}
</Modal>
