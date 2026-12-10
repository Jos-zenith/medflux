<script lang="ts">
	import { RISK_LEVELS, type RiskCounts } from '$lib/api/types';
	import { fmtInt } from '$lib/format';
	import { RISK_COLOR } from './theme';

	let { counts, labels = true }: { counts: RiskCounts; labels?: boolean } = $props();

	const total = $derived(RISK_LEVELS.reduce((sum, level) => sum + (counts[level] ?? 0), 0));
	const NAMES = { CRITICAL: 'Critical', HIGH: 'High', MEDIUM: 'Medium', LOW: 'Low' } as const;
	const TEXT = { CRITICAL: '#ffffff', HIGH: '#10171a', MEDIUM: '#1b2328', LOW: '#ffffff' } as const;
</script>

<!-- Tall segmented bar: one whole (all series), split by risk level; each block prints its count when it fits. -->
<div
	class="flex h-7 w-full gap-[2px]"
	role="img"
	aria-label={RISK_LEVELS.map((l) => `${NAMES[l]} ${counts[l] ?? 0}`).join(', ') + ` of ${total} series`}
>
	{#each RISK_LEVELS as level (level)}
		{@const value = counts[level] ?? 0}
		{#if value > 0}
			{@const share = value / Math.max(total, 1)}
			<div
				class="flex h-full min-w-[4px] items-center overflow-hidden rounded-[4px] px-2 text-xs font-semibold tabular-nums"
				style:flex-grow={value}
				style:flex-basis="0"
				style:background={RISK_COLOR[level]}
				style:color={TEXT[level]}
				title="{NAMES[level]}: {fmtInt(value)} series ({(share * 100).toFixed(1)}%)"
			>
				{#if labels && share > 0.045}{fmtInt(value)}{/if}
			</div>
		{/if}
	{/each}
</div>
<ul class="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-2">
	{#each RISK_LEVELS as level (level)}
		<li class="inline-flex items-center gap-1.5">
			<span class="inline-block h-2.5 w-2.5 rounded-[2px]" style:background={RISK_COLOR[level]}></span>
			{NAMES[level]}
			{#if !labels || (counts[level] ?? 0) / Math.max(total, 1) <= 0.045}<span class="tnum font-semibold text-ink">{fmtInt(counts[level] ?? 0)}</span>{/if}
		</li>
	{/each}
</ul>
