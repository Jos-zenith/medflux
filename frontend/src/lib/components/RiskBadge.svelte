<script lang="ts">
	import { Ban, CircleCheck, CircleExclamationPoint, OctagonExclamationPoint, TriangleExclamationPoint } from '@lucide/svelte';

	interface Props {
		level: string;
		label?: string;
		size?: 'sm' | 'md';
	}

	let { level, label, size = 'md' }: Props = $props();

	const META = {
		CRITICAL: { icon: OctagonExclamationPoint, color: 'var(--color-risk-critical)', wash: 'var(--color-risk-critical-wash)', text: 'Critical' },
		HIGH: { icon: TriangleExclamationPoint, color: 'var(--color-risk-high)', wash: 'var(--color-risk-high-wash)', text: 'High' },
		MEDIUM: { icon: CircleExclamationPoint, color: 'var(--color-risk-medium-ink)', wash: 'var(--color-risk-medium-wash)', text: 'Medium' },
		LOW: { icon: CircleCheck, color: 'var(--color-risk-low)', wash: 'var(--color-risk-low-wash)', text: 'Low' },
		NORMAL: { icon: CircleCheck, color: 'var(--color-risk-low)', wash: 'var(--color-risk-low-wash)', text: 'Normal' },
		EXPIRED: { icon: Ban, color: 'var(--color-ink)', wash: 'var(--color-sunken)', text: 'Expired' }
	} as const;

	const meta = $derived(META[level as keyof typeof META] ?? META.LOW);
	const Icon = $derived(meta.icon);
</script>

<span
	class="inline-flex items-center gap-1 rounded-[3px] border border-black/5 font-semibold whitespace-nowrap text-ink"
	class:badge-sm={size === 'sm'}
	class:badge-md={size === 'md'}
	style:background={meta.wash}
>
	<Icon size={size === 'sm' ? 12 : 13} color={meta.color} strokeWidth={2.4} aria-hidden="true" />
	{label ?? meta.text}
</span>

<style>
	.badge-md {
		height: 1.375rem;
		padding: 0 0.45rem 0 0.35rem;
		font-size: 0.75rem;
	}
	.badge-sm {
		height: 1.2rem;
		padding: 0 0.35rem 0 0.25rem;
		font-size: 0.6875rem;
	}
</style>
