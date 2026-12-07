<script lang="ts">
	import Modal from './Modal.svelte';

	interface Props {
		open: boolean;
		title: string;
		description?: string;
		confirmLabel: string;
		danger?: boolean;
		required?: boolean;
		onconfirm: (reason: string) => Promise<void>;
	}

	let { open = $bindable(false), title, description, confirmLabel, danger = false, required = true, onconfirm }: Props = $props();
	let reason = $state('');
	let busy = $state(false);
	const valid = $derived(!required || reason.trim().length >= 3);

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (!valid || busy) return;
		busy = true;
		try {
			await onconfirm(reason.trim());
			open = false;
			reason = '';
		} finally {
			busy = false;
		}
	}
</script>

<Modal bind:open {title} {description} size="sm">
	<form id="reason-form" onsubmit={submit} class="field">
		<label class="label" for="reason-input">Reason {required ? '(required, recorded in the audit log)' : '(optional)'}</label>
		<textarea id="reason-input" class="textarea" bind:value={reason} maxlength="500" placeholder="State why, for the audit trail"></textarea>
	</form>
	{#snippet footer()}
		<button type="button" class="btn btn-ghost" onclick={() => (open = false)}>Cancel</button>
		<button type="submit" form="reason-form" class="btn {danger ? 'btn-danger' : 'btn-primary'}" disabled={!valid || busy}>
			{busy ? 'Working…' : confirmLabel}
		</button>
	{/snippet}
</Modal>
