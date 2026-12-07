<script lang="ts">
	import { ChevronLeft, ChevronRight } from '@lucide/svelte';
	import { fmtInt } from '$lib/format';

	interface Props {
		total: number;
		limit: number;
		offset: number;
		onchange: (offset: number) => void;
	}
	let { total, limit, offset, onchange }: Props = $props();
	const from = $derived(total === 0 ? 0 : offset + 1);
	const to = $derived(Math.min(offset + limit, total));
</script>

<div class="flex items-center justify-between gap-3 border-t border-line px-4 py-2.5 text-xs text-ink-2">
	<span class="tnum">{fmtInt(from)}–{fmtInt(to)} of {fmtInt(total)}</span>
	<div class="flex gap-1">
		<button type="button" class="btn btn-ghost btn-sm" disabled={offset === 0} onclick={() => onchange(Math.max(0, offset - limit))}>
			<ChevronLeft size={14} /> Previous
		</button>
		<button type="button" class="btn btn-ghost btn-sm" disabled={to >= total} onclick={() => onchange(offset + limit)}>
			Next <ChevronRight size={14} />
		</button>
	</div>
</div>
