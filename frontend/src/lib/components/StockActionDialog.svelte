<script module lang="ts">
	export type StockAction = 'consumption' | 'receipt' | 'adjustment' | 'reservation';
</script>

<script lang="ts">
	import { api, newIdempotencyKey } from '$lib/api/client';
	import type { Batch, SeriesRow } from '$lib/api/types';
	import { fmtDate, fmtInt } from '$lib/format';
	import { notify } from '$lib/toast';
	import Modal from './Modal.svelte';

	interface Props {
		open: boolean;
		action: StockAction;
		facilityId: number;
		medicineId: number;
		unit: string;
		batches: Batch[];
		simulationDate: string;
		ondone: (result: { before?: SeriesRow | null; after?: SeriesRow | null; action: StockAction }) => void;
	}

	let { open = $bindable(false), action, facilityId, medicineId, unit, batches, simulationDate, ondone }: Props = $props();

	const TITLES: Record<StockAction, [string, string]> = {
		consumption: ['Record dispensing', 'Deducted from batches First-Expiry-First-Out; forecasts and risk are recalculated immediately.'],
		receipt: ['Receive stock', 'Creates or tops up a batch and writes a RECEIPT entry to the append-only ledger.'],
		adjustment: ['Adjust or write off', 'Signed correction to one batch. Write-offs remove expired or damaged stock.'],
		reservation: ['Reserve for clinical use', 'Earmarks stock for a scheduled need. Reserved stock is excluded from usable stock and from transfers.']
	};

	let key = $state(newIdempotencyKey());
	let busy = $state(false);
	let error = $state<string | null>(null);
	let fieldErrors = $state<Record<string, string>>({});

	let quantity = $state<number | null>(null);
	let day = $state('');
	let batchId = $state('');
	let movementType = $state<'ADJUSTMENT' | 'EXPIRY_WRITE_OFF'>('ADJUSTMENT');
	let reason = $state('');
	let batchNo = $state('');
	let manufacturingDate = $state('');
	let expiryDate = $state('');

	const liveBatches = $derived(batches.filter((b) => b.quantity > 0));

	$effect(() => {
		if (open) {
			key = newIdempotencyKey();
			error = null;
			fieldErrors = {};
			quantity = null;
			day = simulationDate;
			batchId = liveBatches[0] ? String(liveBatches[0].id) : '';
			movementType = 'ADJUSTMENT';
			reason = '';
			batchNo = '';
			manufacturingDate = '';
			expiryDate = '';
		}
	});

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (busy) return;
		busy = true;
		error = null;
		fieldErrors = {};
		try {
			if (action === 'consumption') {
				const result = await api.post<{ series_before: SeriesRow | null; series_after: SeriesRow | null }>(
					'/consumption',
					{ facility_id: facilityId, medicine_id: medicineId, quantity, date: day || null },
					key
				);
				notify.success('Dispensing recorded', `${fmtInt(quantity)} ${unit} deducted FEFO; risk recalculated.`);
				ondone({ before: result.series_before, after: result.series_after, action });
			} else if (action === 'receipt') {
				const result = await api.post<{ series: SeriesRow }>(
					'/inventory/receipts',
					{
						facility_id: facilityId,
						medicine_id: medicineId,
						batch_no: batchNo,
						manufacturing_date: manufacturingDate,
						expiry_date: expiryDate,
						quantity,
						reason: reason || 'Goods received'
					},
					key
				);
				notify.success('Stock received', `${fmtInt(quantity)} ${unit} into batch ${batchNo}.`);
				ondone({ after: result.series, action });
			} else if (action === 'adjustment') {
				const result = await api.post<{ series: SeriesRow }>(
					'/inventory/movements',
					{ batch_id: Number(batchId), movement_type: movementType, quantity, reason },
					key
				);
				notify.success(movementType === 'EXPIRY_WRITE_OFF' ? 'Write-off recorded' : 'Adjustment recorded', reason);
				ondone({ after: result.series, action });
			} else {
				await api.post('/inventory/reservations', { batch_id: Number(batchId), quantity, reason }, key);
				notify.success('Stock reserved', `${fmtInt(quantity)} ${unit} for: ${reason}`);
				ondone({ action });
			}
			open = false;
		} catch (e) {
			const err = e as { message?: string; fieldErrors?: Record<string, string> };
			error = err.message ?? 'The action could not be recorded.';
			fieldErrors = err.fieldErrors ?? {};
		} finally {
			busy = false;
		}
	}
</script>

<Modal bind:open title={TITLES[action][0]} description={TITLES[action][1]} size="sm">
	<form id="stock-action" class="space-y-3" onsubmit={submit}>
		{#if action === 'adjustment' || action === 'reservation'}
			<div class="field">
				<label class="label" for="sa-batch">Batch</label>
				<select id="sa-batch" class="select-native" bind:value={batchId} required>
					{#each liveBatches as b (b.id)}
						<option value={String(b.id)}>{b.batch_no} · {fmtInt(b.quantity)} on hand · {fmtInt(b.usable)} usable · expires {fmtDate(b.expiry_date)}</option>
					{/each}
				</select>
			</div>
		{/if}
		{#if action === 'adjustment'}
			<fieldset class="field">
				<legend class="label mb-1">Type</legend>
				<div class="flex gap-4 text-sm">
					<label class="flex items-center gap-1.5"><input type="radio" class="check" value="ADJUSTMENT" bind:group={movementType} /> Stock-count correction</label>
					<label class="flex items-center gap-1.5"><input type="radio" class="check" value="EXPIRY_WRITE_OFF" bind:group={movementType} /> Expiry / damage write-off</label>
				</div>
			</fieldset>
		{/if}
		{#if action === 'receipt'}
			<div class="grid grid-cols-2 gap-3">
				<div class="field col-span-2">
					<label class="label" for="sa-batchno">Batch number</label>
					<input id="sa-batchno" class="input" bind:value={batchNo} minlength="2" required aria-invalid={!!fieldErrors.batch_no} />
				</div>
				<div class="field">
					<label class="label" for="sa-mfg">Manufactured</label>
					<input id="sa-mfg" class="input" type="date" bind:value={manufacturingDate} required />
				</div>
				<div class="field">
					<label class="label" for="sa-exp">Expires</label>
					<input id="sa-exp" class="input" type="date" bind:value={expiryDate} required />
				</div>
			</div>
		{/if}
		<div class="field">
			<label class="label" for="sa-qty">
				Quantity ({unit}){action === 'adjustment' ? ' — negative reduces stock' : ''}
			</label>
			<input
				id="sa-qty"
				class="input tnum"
				type="number"
				step="1"
				min={action === 'adjustment' ? undefined : 1}
				bind:value={quantity}
				required
				aria-invalid={!!fieldErrors.quantity}
			/>
			{#if fieldErrors.quantity}<p class="hint !text-risk-critical-ink">{fieldErrors.quantity}</p>{/if}
		</div>
		{#if action === 'consumption'}
			<div class="field">
				<label class="label" for="sa-date">Business date</label>
				<input id="sa-date" class="input" type="date" bind:value={day} max={simulationDate} />
				<p class="hint">Defaults to the simulation date. A late entry for an earlier day still updates the forecast.</p>
			</div>
		{/if}
		{#if action !== 'consumption'}
			<div class="field">
				<label class="label" for="sa-reason">Reason {action === 'receipt' ? '(optional)' : '(required, audited)'}</label>
				<input id="sa-reason" class="input" bind:value={reason} minlength={action === 'receipt' ? 0 : 3} required={action !== 'receipt'} />
			</div>
		{/if}
		{#if error}
			<p class="rounded border border-risk-critical/30 bg-risk-critical-wash px-3 py-2 text-sm text-risk-critical-ink" role="alert">{error}</p>
		{/if}
	</form>
	{#snippet footer()}
		<button type="button" class="btn btn-ghost" onclick={() => (open = false)}>Cancel</button>
		<button type="submit" form="stock-action" class="btn btn-primary" disabled={busy}>{busy ? 'Recording…' : TITLES[action][0]}</button>
	{/snippet}
</Modal>
