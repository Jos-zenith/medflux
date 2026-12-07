<script lang="ts">
	import { TriangleExclamationPoint } from '@lucide/svelte';
	import { flagLabel } from '$lib/format';

	let { flags }: { flags: string[] } = $props();
</script>

{#if flags.length}
	<span class="inline-flex flex-wrap gap-1">
		{#each flags as flag (flag)}
			<span class="chip" title="Data-quality flag: {flagLabel(flag)}">
				<TriangleExclamationPoint size={11} class="text-risk-high" aria-hidden="true" />{flagLabel(flag)}
			</span>
		{/each}
	</span>
{/if}
