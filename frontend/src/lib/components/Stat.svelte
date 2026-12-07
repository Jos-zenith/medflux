<script lang="ts">
	import type { Snippet } from 'svelte';

	interface Props {
		label: string;
		value: string;
		sub?: string;
		href?: string;
		children?: Snippet;
	}
	let { label, value, sub, href, children }: Props = $props();
</script>

<svelte:element
	this={href ? 'a' : 'div'}
	{href}
	class="panel block px-4 py-3 {href ? 'transition-colors hover:border-line-strong hover:bg-white' : ''}"
>
	<p class="text-xs font-semibold text-ink-2">{label}</p>
	<p class="mt-1 text-[1.75rem] leading-none font-semibold text-ink">{value}</p>
	{#if sub}<p class="mt-1.5 text-xs text-ink-2">{sub}</p>{/if}
	{@render children?.()}
</svelte:element>
