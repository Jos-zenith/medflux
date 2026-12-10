<script lang="ts">
	import '../app.css';
	import { onMount, type Snippet } from 'svelte';
	import AppToaster from '$lib/components/AppToaster.svelte';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import AppShell from '$lib/layouts/AppShell.svelte';
	import { session } from '$lib/session.svelte';

	let { children }: { children: Snippet } = $props();

	onMount(() => {
		void session.init();
	});
</script>

{#if !session.ready}
	<Loading label="Starting MedFlux…" />
{:else if session.user}
	<AppShell>{@render children()}</AppShell>
{:else}
	<div class="mx-auto max-w-xl px-4 py-16">
		<ErrorState title="Could not start MedFlux" message={session.error ?? 'The MedFlux API did not respond.'} retry={() => void session.connect()} />
	</div>
{/if}
<AppToaster />
