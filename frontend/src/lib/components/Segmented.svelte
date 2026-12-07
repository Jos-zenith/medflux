<script lang="ts">
	interface Item {
		value: string;
		label: string;
		count?: number | null;
	}
	interface Props {
		items: Item[];
		value: string;
		label: string;
		onchange?: (value: string) => void;
	}
	let { items, value = $bindable(''), label, onchange }: Props = $props();
</script>

<div class="inline-flex flex-wrap overflow-hidden rounded border border-line-strong bg-white" role="group" aria-label={label}>
	{#each items as item, i (item.value)}
		<button
			type="button"
			class="inline-flex h-[2.125rem] items-center gap-1.5 px-3 text-[0.8125rem] font-semibold transition-colors {i > 0 ? 'border-l border-line' : ''} {value ===
			item.value
				? 'bg-ink text-panel'
				: 'text-ink-2 hover:bg-sunken hover:text-ink'}"
			aria-pressed={value === item.value}
			onclick={() => {
				value = item.value;
				onchange?.(item.value);
			}}
		>
			{item.label}
			{#if item.count !== undefined && item.count !== null}
				<span class="tnum rounded-full px-1.5 text-[0.6875rem] {value === item.value ? 'bg-white/15' : 'bg-sunken'}">{item.count}</span>
			{/if}
		</button>
	{/each}
</div>
