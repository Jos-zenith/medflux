<script lang="ts">
	import { CircleCheck, CircleX } from '@lucide/svelte';
	import type { ConstraintCheck } from '$lib/api/types';

	let { checks }: { checks: ConstraintCheck[] } = $props();
</script>

<ul class="divide-y divide-line rounded border border-line bg-panel">
	{#each checks as check (check.code)}
		<li class="flex items-start gap-2.5 px-3 py-2">
			{#if check.passed}
				<CircleCheck size={16} class="mt-0.5 shrink-0 text-risk-low" aria-label="Passed" />
			{:else}
				<CircleX size={16} class="mt-0.5 shrink-0 text-risk-critical" aria-label="Failed" />
			{/if}
			<div class="min-w-0 flex-1">
				<p class="text-sm font-semibold">{check.label}</p>
				<p class="text-xs text-ink-2">{check.detail}</p>
			</div>
			{#if check.value !== null && check.limit !== null}
				<span class="code tnum shrink-0">{check.value} / {check.limit}</span>
			{/if}
		</li>
	{/each}
</ul>
