<script lang="ts">
	import { SignalHigh, SignalLow, SignalMedium } from '@lucide/svelte';

	let { level, showLabel = true }: { level: string; showLabel?: boolean } = $props();
	const META = {
		HIGH: { icon: SignalHigh, text: 'High confidence' },
		MEDIUM: { icon: SignalMedium, text: 'Medium confidence' },
		LOW: { icon: SignalLow, text: 'Low confidence' }
	} as const;
	const meta = $derived(META[level as keyof typeof META] ?? META.LOW);
	const Icon = $derived(meta.icon);
</script>

<span class="inline-flex items-center gap-1 text-xs whitespace-nowrap text-ink-2" title={meta.text}>
	<Icon size={14} strokeWidth={2.2} aria-hidden="true" />
	{showLabel ? meta.text : level.charAt(0) + level.slice(1).toLowerCase()}
</span>
