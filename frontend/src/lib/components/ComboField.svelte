<script lang="ts">
	import { Combobox } from '@ark-ui/svelte/combobox';
	import { useListCollection } from '@ark-ui/svelte/collection';
	import { Portal } from '@ark-ui/svelte/portal';
	import { Check, ChevronDown } from '@lucide/svelte';
	import type { Option } from './SelectField.svelte';

	interface Props {
		items: Option[];
		value: string;
		label?: string;
		placeholder?: string;
		onchange?: (value: string) => void;
		class?: string;
	}

	let { items, value = $bindable(''), label, placeholder = 'Search…', onchange, class: className = '' }: Props = $props();

	const list = useListCollection<Option>({
		initialItems: [],
		filter: (text, query) => text.toLowerCase().includes(query.toLowerCase())
	});

	$effect(() => {
		list.set(items);
	});

	// Show the selected item's label even when the value is set from outside (a deep link, or before the
	// options finished loading). Typing updates the text through onInputValueChange and does not re-run this.
	let inputValue = $state('');
	$effect(() => {
		inputValue = items.find((item) => item.value === value)?.label ?? '';
	});
</script>

<Combobox.Root
	collection={list.collection()}
	value={value ? [value] : []}
	{inputValue}
	onValueChange={(details) => {
		value = details.value[0] ?? '';
		onchange?.(value);
	}}
	onInputValueChange={(details) => {
		inputValue = details.inputValue;
		list.filter(details.inputValue);
	}}
	onOpenChange={(details) => {
		if (!details.open) list.filter('');
	}}
	openOnClick
	selectionBehavior="replace"
	positioning={{ sameWidth: true, gutter: 4 }}
	class="field {className}"
>
	{#if label}<Combobox.Label class="label">{label}</Combobox.Label>{/if}
	<Combobox.Control class="relative">
		<Combobox.Input class="input pr-8" {placeholder} />
		<Combobox.Trigger class="absolute top-0 right-0 flex h-full w-8 items-center justify-center text-ink-2" aria-label="Show options">
			<ChevronDown size={14} />
		</Combobox.Trigger>
	</Combobox.Control>
	<Portal>
		<Combobox.Positioner>
			<Combobox.Content class="floating select-content">
				{#each list.collection().items as item (item.value)}
					<Combobox.Item {item} class="select-item">
						<Combobox.ItemText>{item.label}</Combobox.ItemText>
						<Combobox.ItemIndicator><Check size={14} strokeWidth={2.6} /></Combobox.ItemIndicator>
					</Combobox.Item>
				{:else}
					<p class="px-3 py-2 text-sm text-ink-2">No matches</p>
				{/each}
			</Combobox.Content>
		</Combobox.Positioner>
	</Portal>
</Combobox.Root>
