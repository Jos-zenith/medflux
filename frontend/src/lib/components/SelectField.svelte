<script module lang="ts">
	export interface Option {
		value: string;
		label: string;
		disabled?: boolean;
	}
</script>

<script lang="ts">
	import { Portal } from '@ark-ui/svelte/portal';
	import { Select, createListCollection } from '@ark-ui/svelte/select';
	import { Check, ChevronDown } from '@lucide/svelte';

	interface Props {
		items: Option[];
		value: string;
		label?: string;
		/** Accessible name for a select that has no visible `label`. */
		ariaLabel?: string;
		placeholder?: string;
		onchange?: (value: string) => void;
		class?: string;
		disabled?: boolean;
	}

	let { items, value = $bindable(''), label, ariaLabel, placeholder = 'Select…', onchange, class: className = '', disabled = false }: Props = $props();
	const collection = $derived(createListCollection({ items }));
</script>

<Select.Root
	{collection}
	{disabled}
	value={items.some((i) => i.value === value) ? [value] : []}
	onValueChange={(details) => {
		value = details.value[0] ?? '';
		onchange?.(value);
	}}
	positioning={{ sameWidth: true, gutter: 4 }}
	class="field {className}"
>
	{#if label}<Select.Label class="label">{label}</Select.Label>{/if}
	<Select.Control>
		<Select.Trigger class="select-trigger" aria-label={label ? undefined : ariaLabel}>
			<Select.ValueText {placeholder} class="truncate" />
			<Select.Indicator class="text-ink-2"><ChevronDown size={14} /></Select.Indicator>
		</Select.Trigger>
	</Select.Control>
	<Portal>
		<Select.Positioner>
			<Select.Content class="floating select-content">
				{#each items as item (item.value)}
					<Select.Item {item} class="select-item">
						<Select.ItemText>{item.label}</Select.ItemText>
						<Select.ItemIndicator><Check size={14} strokeWidth={2.6} /></Select.ItemIndicator>
					</Select.Item>
				{/each}
			</Select.Content>
		</Select.Positioner>
	</Portal>
	<Select.HiddenSelect />
</Select.Root>
