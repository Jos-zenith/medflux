<script lang="ts">
	import { CircleX, RefreshCw } from '@lucide/svelte';
	let { message, retry, title = 'Could not load this view' }: { message: string; retry?: () => void; title?: string } = $props();
</script>

<div class="panel flex items-start gap-3 border-risk-critical/40 p-4" role="alert">
	<CircleX size={18} class="mt-0.5 shrink-0 text-risk-critical" aria-hidden="true" />
	<div class="min-w-0 flex-1">
		<p class="font-semibold">{title}</p>
		<p class="mt-0.5 text-sm text-ink-2">{message}</p>
	</div>
	{#if retry}
		<button type="button" class="btn btn-sm" onclick={retry}><RefreshCw size={13} /> Retry</button>
	{/if}
</div>
