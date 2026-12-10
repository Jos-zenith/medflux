<script lang="ts">
	import { ShieldCheck, ShieldExclamationPoint, ShieldQuestionMark } from '@lucide/svelte';
	import type { LegalityMode } from '$lib/api/types';

	interface Props {
		mode: LegalityMode | string | null | undefined;
		/** Show a short label next to the icon (default) or the icon alone. */
		showLabel?: boolean;
	}
	let { mode, showLabel = true }: Props = $props();

	const META = {
		SAME_ENTITY: { icon: ShieldCheck, text: 'Same legal entity', hint: 'Routine rebalancing is permitted.', wash: 'var(--color-risk-low-wash)', color: 'var(--color-risk-low)' },
		CROSS_ENTITY_PATIENT: {
			icon: ShieldQuestionMark,
			text: 'Patient request only',
			hint: 'Different legal entities: only the quantity for an open patient-specific request may move.',
			wash: 'var(--color-info-wash)',
			color: 'var(--color-info)'
		},
		CROSS_ENTITY_BLOCKED: {
			icon: ShieldExclamationPoint,
			text: 'Different legal entity',
			hint: 'Routine rebalancing is not permitted between different legal entities.',
			wash: 'var(--color-risk-critical-wash)',
			color: 'var(--color-risk-critical)'
		}
	} as const;

	const meta = $derived(mode ? META[mode as keyof typeof META] : undefined);
	const Icon = $derived(meta?.icon);
</script>

{#if meta && Icon}
	<span
		class="inline-flex h-[1.375rem] items-center gap-1 rounded-[3px] border border-black/5 pr-1.5 pl-1 text-xs font-semibold whitespace-nowrap text-ink"
		style:background={meta.wash}
		title={meta.hint}
	>
		<Icon size={13} color={meta.color} strokeWidth={2.3} aria-hidden="true" />
		{#if showLabel}{meta.text}{:else}<span class="sr-only">{meta.text}</span>{/if}
	</span>
{:else if mode === null}
	<span class="text-xs text-ink-3" title="This record pre-dates the legality check.">Not recorded</span>
{/if}
