<script lang="ts">
	import { Dialog } from '@ark-ui/svelte/dialog';
	import { Portal } from '@ark-ui/svelte/portal';
	import { X } from '@lucide/svelte';
	import type { Snippet } from 'svelte';

	interface Props {
		open: boolean;
		title: string;
		description?: string;
		size?: 'sm' | 'md' | 'lg' | 'xl';
		drawer?: boolean;
		children: Snippet;
		footer?: Snippet;
		onclose?: () => void;
	}

	let { open = $bindable(false), title, description, size = 'md', drawer = false, children, footer, onclose }: Props = $props();
	const widths = { sm: 'max-w-md', md: 'max-w-xl', lg: 'max-w-3xl', xl: 'max-w-5xl' };
</script>

<Dialog.Root
	bind:open
	lazyMount
	unmountOnExit
	onOpenChange={(details) => {
		if (!details.open) onclose?.();
	}}
>
	<Portal>
		<Dialog.Backdrop class="backdrop" />
		<Dialog.Positioner class={drawer ? 'drawer-positioner' : 'dialog-positioner'}>
			<Dialog.Content
				class="floating flex w-full flex-col {drawer ? 'h-full rounded-none border-y-0 border-r-0' : widths[size]} max-h-full"
			>
				<header class="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
					<div class="min-w-0">
						<Dialog.Title class="text-base font-semibold">{title}</Dialog.Title>
						{#if description}
							<Dialog.Description class="mt-0.5 text-sm text-ink-2">{description}</Dialog.Description>
						{/if}
					</div>
					<Dialog.CloseTrigger class="btn btn-ghost btn-sm -mr-2" aria-label="Close">
						<X size={16} />
					</Dialog.CloseTrigger>
				</header>
				<div class="min-h-0 flex-1 overflow-y-auto px-5 py-4">
					{@render children()}
				</div>
				{#if footer}
					<footer class="flex flex-wrap items-center justify-end gap-2 border-t border-line bg-sunken/60 px-5 py-3">
						{@render footer()}
					</footer>
				{/if}
			</Dialog.Content>
		</Dialog.Positioner>
	</Portal>
</Dialog.Root>
