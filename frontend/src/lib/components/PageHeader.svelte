<script lang="ts">
	import type { Snippet } from 'svelte';

	interface Props {
		eyebrow?: string;
		title: string;
		description?: string;
		actions?: Snippet;
		meta?: Snippet;
	}
	let { eyebrow, title, description, actions, meta }: Props = $props();
</script>

<header class="mb-5 flex flex-wrap items-end justify-between gap-4">
	<div class="max-w-3xl min-w-0">
		{#if eyebrow}<p class="eyebrow mb-1">{eyebrow}</p>{/if}
		<h1 class="text-[1.625rem] leading-tight font-semibold text-ink">{title}</h1>
		{#if description}<p class="mt-1.5 text-[0.875rem] text-ink-2">{description}</p>{/if}
		{@render meta?.()}
	</div>
	{#if actions}
		<div class="flex flex-wrap items-center gap-2">{@render actions()}</div>
	{/if}
</header>
