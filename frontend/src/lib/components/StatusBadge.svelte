<script lang="ts">
	import { Ban, Check, CircleCheck, CircleDot, CircleX, Clock, FileText, RotateCcw, ShieldCheck, Truck } from '@lucide/svelte';
	import { sentenceCase } from '$lib/format';

	let { status }: { status: string } = $props();

	const META: Record<string, { icon: typeof Clock; wash: string; color: string; text?: string }> = {
		PENDING_APPROVAL: { icon: Clock, wash: 'var(--color-risk-medium-wash)', color: 'var(--color-risk-medium-ink)', text: 'Pending approval' },
		APPROVED: { icon: Truck, wash: 'var(--color-info-wash)', color: 'var(--color-info)', text: 'Approved · reserved' },
		COMPLETED: { icon: CircleCheck, wash: 'var(--color-risk-low-wash)', color: 'var(--color-risk-low)' },
		REJECTED: { icon: CircleX, wash: 'var(--color-risk-critical-wash)', color: 'var(--color-risk-critical)' },
		CANCELLED: { icon: Ban, wash: 'var(--color-sunken)', color: 'var(--color-ink-2)' },
		DRAFT: { icon: FileText, wash: 'var(--color-sunken)', color: 'var(--color-ink-2)' },
		SUBMITTED: { icon: Clock, wash: 'var(--color-info-wash)', color: 'var(--color-info)' },
		CONFIRMED: { icon: ShieldCheck, wash: 'var(--color-info-wash)', color: 'var(--color-info)' },
		RECEIVED: { icon: CircleCheck, wash: 'var(--color-risk-low-wash)', color: 'var(--color-risk-low)' },
		OPEN: { icon: CircleDot, wash: 'var(--color-sage-50)', color: 'var(--color-sage-700)' },
		ACCEPTED: { icon: Check, wash: 'var(--color-risk-low-wash)', color: 'var(--color-risk-low)', text: 'Actioned' },
		DISMISSED: { icon: Ban, wash: 'var(--color-sunken)', color: 'var(--color-ink-2)' },
		SUPERSEDED: { icon: RotateCcw, wash: 'var(--color-sunken)', color: 'var(--color-ink-2)' },
		EXPIRED: { icon: Ban, wash: 'var(--color-sunken)', color: 'var(--color-ink-2)' },
		ACTIVE: { icon: CircleDot, wash: 'var(--color-info-wash)', color: 'var(--color-info)' },
		RELEASED: { icon: RotateCcw, wash: 'var(--color-sunken)', color: 'var(--color-ink-2)' },
		FULFILLED: { icon: CircleCheck, wash: 'var(--color-risk-low-wash)', color: 'var(--color-risk-low)' }
	};
	const meta = $derived(META[status] ?? { icon: CircleDot, wash: 'var(--color-sunken)', color: 'var(--color-ink-2)' });
	const Icon = $derived(meta.icon);
</script>

<span
	class="inline-flex h-[1.375rem] items-center gap-1 rounded-[3px] border border-black/5 pr-1.5 pl-1 text-xs font-semibold whitespace-nowrap text-ink"
	style:background={meta.wash}
>
	<Icon size={13} color={meta.color} strokeWidth={2.3} aria-hidden="true" />
	{meta.text ?? sentenceCase(status)}
</span>
