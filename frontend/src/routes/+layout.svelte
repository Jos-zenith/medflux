<script lang="ts">
	import '../app.css';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onMount, type Snippet } from 'svelte';
	import AppToaster from '$lib/components/AppToaster.svelte';
	import Loading from '$lib/components/Loading.svelte';
	import AppShell from '$lib/layouts/AppShell.svelte';
	import { session } from '$lib/session.svelte';

	let { children }: { children: Snippet } = $props();

	const isPublic = $derived(page.url.pathname === '/login');

	onMount(() => {
		void session.init();
	});

	function safeNext(value: string | null): string {
		return value && value.startsWith('/') && !value.startsWith('//') && value !== '/login' ? value : '/dashboard';
	}

	$effect(() => {
		if (!session.ready) return;
		if (!session.user && !isPublic) {
			const next = page.url.pathname + page.url.search;
			goto(`/login?next=${encodeURIComponent(next)}`, { replaceState: true });
		} else if (session.user && isPublic) {
			goto(safeNext(page.url.searchParams.get('next')), { replaceState: true });
		}
	});
</script>

{#if !session.ready}
	<Loading label="Starting MedFlux…" />
{:else if isPublic}
	{@render children()}
{:else if session.user}
	<AppShell>{@render children()}</AppShell>
{/if}
<AppToaster />
