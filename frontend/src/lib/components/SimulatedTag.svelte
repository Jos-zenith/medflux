<script lang="ts">
	import { FlaskConical } from '@lucide/svelte';
	let { label = 'Simulated data' }: { label?: string } = $props();
</script>

<span
	class="inline-flex h-[1.375rem] items-center gap-1 rounded-[3px] border border-dashed border-ink/40 bg-panel px-1.5 text-[0.6875rem] font-bold tracking-wide text-ink uppercase"
	title="All facilities, medicines, stock and consumption are simulated. No patient data is stored."
>
	<FlaskConical size={12} aria-hidden="true" />
	{label}
</span>
