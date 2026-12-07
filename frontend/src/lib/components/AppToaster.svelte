<script lang="ts">
	import { Toast, Toaster } from '@ark-ui/svelte/toast';
	import { CircleCheck, CircleX, Info, X } from '@lucide/svelte';
	import { toaster } from '$lib/toast';
</script>

<Toaster {toaster}>
	{#snippet children(toast)}
		{@const t = toast()}
		<Toast.Root class="floating w-[min(380px,calc(100vw-2rem))] border-l-4 p-3 pr-9 {t.type === 'error' ? 'border-l-risk-critical' : t.type === 'success' ? 'border-l-risk-low' : 'border-l-info'}">
			<div class="flex items-start gap-2">
				{#if t.type === 'error'}
					<CircleX size={16} class="mt-0.5 shrink-0 text-risk-critical" />
				{:else if t.type === 'success'}
					<CircleCheck size={16} class="mt-0.5 shrink-0 text-risk-low" />
				{:else}
					<Info size={16} class="mt-0.5 shrink-0 text-info" />
				{/if}
				<div class="min-w-0">
					<Toast.Title class="text-sm font-semibold">{t.title}</Toast.Title>
					{#if t.description}<Toast.Description class="mt-0.5 text-sm text-ink-2">{t.description}</Toast.Description>{/if}
				</div>
			</div>
			<Toast.CloseTrigger class="absolute top-2 right-2 rounded p-1 text-ink-2 hover:bg-sunken" aria-label="Dismiss">
				<X size={14} />
			</Toast.CloseTrigger>
		</Toast.Root>
	{/snippet}
</Toaster>
