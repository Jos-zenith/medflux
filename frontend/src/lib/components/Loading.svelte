<script lang="ts">
	import { LoaderCircle } from '@lucide/svelte';
	let { label = 'Loading…', inline = false }: { label?: string; inline?: boolean } = $props();
</script>

<div class="flex items-center gap-2 text-sm text-ink-2 {inline ? '' : 'justify-center py-12'}" role="status" aria-live="polite">
	<LoaderCircle size={16} class="animate-spin" aria-hidden="true" />
	{label}
</div>
