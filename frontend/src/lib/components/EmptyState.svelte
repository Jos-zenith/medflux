<script lang="ts">
	import { Info } from '@lucide/svelte';
	import type { Snippet } from 'svelte';

	interface Props {
		title: string;
		body?: string;
		children?: Snippet;
		compact?: boolean;
	}
	let { title, body, children, compact = false }: Props = $props();
</script>

<div class="flex flex-col items-center text-center {compact ? 'py-6' : 'py-12'} px-4">
	<div class="mb-2 flex h-9 w-9 items-center justify-center rounded border border-line bg-sunken text-ink-2">
		<Info size={17} aria-hidden="true" />
	</div>
	<p class="font-semibold">{title}</p>
	{#if body}<p class="mt-1 max-w-md text-sm text-ink-2">{body}</p>{/if}
	{#if children}<div class="mt-3">{@render children()}</div>{/if}
</div>
