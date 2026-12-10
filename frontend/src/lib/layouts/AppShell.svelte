<script lang="ts">
	import { page } from '$app/state';
	import {
		ArrowLeftRight,
		Boxes,
		Building,
		CalendarClock,
		Check,
		ChevronsUpDown,
		FlaskConical,
		Hourglass,
		LayoutDashboard,
		LoaderCircle,
		Menu,
		ShoppingCart,
		Sparkles,
		TrendingDown,
		X
	} from '@lucide/svelte';
	import type { Snippet } from 'svelte';
	import SimulatedTag from '$lib/components/SimulatedTag.svelte';
	import { scrollableRegions } from '$lib/actions';
	import { DEMO_ROLES } from '$lib/demo-roles';
	import { fmtDate } from '$lib/format';
	import { session } from '$lib/session.svelte';
	import { notify } from '$lib/toast';

	let { children }: { children: Snippet } = $props();
	let navOpen = $state(false);
	let roleMenuOpen = $state(false);
	let switcher = $state<HTMLElement>();
	let switcherButton = $state<HTMLButtonElement>();

	const groups = [
		{
			label: 'Overview',
			items: [{ href: '/dashboard', label: 'Network dashboard', icon: LayoutDashboard }]
		},
		{
			label: 'Detect',
			items: [
				{ href: '/stockout-predictions', label: 'Stock-out predictions', icon: TrendingDown },
				{ href: '/expiry-intelligence', label: 'Expiry intelligence', icon: Hourglass }
			]
		},
		{
			label: 'Act',
			items: [
				{ href: '/redistribution', label: 'Redistribution', icon: ArrowLeftRight },
				{ href: '/procurement', label: 'Procurement', icon: ShoppingCart },
				{ href: '/decisions', label: 'Decision briefs', icon: Sparkles }
			]
		},
		{
			label: 'Evaluate',
			items: [{ href: '/simulator', label: 'Scenario simulator', icon: FlaskConical }]
		},
		{
			label: 'Network',
			items: [
				{ href: '/facilities', label: 'Facilities', icon: Building },
				{ href: '/inventory', label: 'Inventory', icon: Boxes }
			]
		}
	];

	function isActive(href: string): boolean {
		return page.url.pathname === href || page.url.pathname.startsWith(`${href}/`);
	}

	async function pickRole(email: string) {
		roleMenuOpen = false;
		try {
			await session.switchRole(email);
			if (session.user?.email === email) {
				notify.success(`Now viewing as ${session.user.role_name}`, session.user.facility_name ?? session.user.name);
			}
		} catch (e) {
			notify.error('Could not switch role', e);
		}
	}

	function closeRoleMenuOnOutsideClick(event: MouseEvent) {
		if (roleMenuOpen && switcher && !switcher.contains(event.target as Node)) roleMenuOpen = false;
	}

	function closeRoleMenuOnEscape(event: KeyboardEvent) {
		if (event.key === 'Escape' && roleMenuOpen) {
			roleMenuOpen = false;
			switcherButton?.focus();
		}
	}

	$effect(() => {
		void page.url.pathname;
		navOpen = false;
	});
</script>

<svelte:window onclick={closeRoleMenuOnOutsideClick} onkeydown={closeRoleMenuOnEscape} />

<div class="min-h-screen lg:grid lg:grid-cols-[236px_1fr]">
	<a
		href="#main"
		class="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[60] focus:rounded focus:border focus:border-line focus:bg-panel focus:px-3 focus:py-2 focus:text-sm focus:font-semibold focus:text-ink"
	>
		Skip to main content
	</a>
	{#if navOpen}
		<button type="button" class="backdrop lg:hidden" aria-label="Close navigation" onclick={() => (navOpen = false)}></button>
	{/if}
	<aside
		class="fixed inset-y-0 left-0 z-50 flex w-[236px] flex-col border-r border-sage-900 bg-sage-900 text-sage-100 transition-transform lg:sticky lg:top-0 lg:h-screen lg:translate-x-0 {navOpen
			? 'translate-x-0'
			: '-translate-x-full'}"
		aria-label="Primary"
	>
		<div class="flex items-center justify-between px-4 pt-4 pb-3">
			<a href="/dashboard" class="flex items-center gap-2.5">
				<span class="flex h-8 w-8 items-center justify-center rounded border border-sage-500 bg-sage-700">
					<svg viewBox="0 0 32 32" width="20" height="20" aria-hidden="true"
						><path d="M7 23V9l9 8 9-8v14" fill="none" stroke="#fcfbf7" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" /></svg
					>
				</span>
				<span class="leading-tight">
					<span class="block text-[0.95rem] font-bold tracking-wide text-white">MedFlux</span>
					<span class="block text-[0.6875rem] text-sage-300">Supply intelligence network</span>
				</span>
			</a>
			<button type="button" class="rounded p-1 text-sage-300 hover:text-white lg:hidden" aria-label="Close navigation" onclick={() => (navOpen = false)}>
				<X size={18} />
			</button>
		</div>

		<nav class="flex-1 overflow-y-auto px-2 pb-4">
			{#each groups as group (group.label)}
				<p class="mt-4 mb-1 px-2 text-[0.625rem] font-bold tracking-[0.12em] text-sage-300/80 uppercase">{group.label}</p>
				<ul>
					{#each group.items as item (item.href)}
						{@const Icon = item.icon}
						<li>
							<a
								href={item.href}
								class="flex items-center gap-2.5 rounded px-2 py-[0.45rem] text-[0.8125rem] font-medium transition-colors {isActive(item.href)
									? 'bg-panel text-ink shadow-[2px_2px_0_0_#0f1a13]'
									: 'text-sage-100 hover:bg-sage-700/70 hover:text-white'}"
								aria-current={isActive(item.href) ? 'page' : undefined}
							>
								<Icon size={16} strokeWidth={2} aria-hidden="true" />
								{item.label}
							</a>
						</li>
					{/each}
				</ul>
			{/each}
		</nav>

		{#if session.user}
			<div class="relative border-t border-sage-700 px-3 py-3" bind:this={switcher}>
				<p class="px-2 pb-1 text-[0.625rem] font-bold tracking-[0.12em] text-sage-300/80 uppercase">Viewing as</p>
				<button
					type="button"
					class="flex w-full items-center justify-between gap-2 rounded px-2 py-1.5 text-left transition-colors hover:bg-sage-700/70 disabled:opacity-70"
					aria-haspopup="menu"
					aria-expanded={roleMenuOpen}
					disabled={session.switching}
					bind:this={switcherButton}
					onclick={() => (roleMenuOpen = !roleMenuOpen)}
				>
					<span class="min-w-0">
						<span class="block truncate text-sm font-semibold text-white">{session.user.role_name}</span>
						<span class="block truncate text-xs text-sage-300">{[session.user.name, session.user.facility_name].filter(Boolean).join(' · ')}</span>
					</span>
					{#if session.switching}
						<LoaderCircle size={14} class="shrink-0 animate-spin text-sage-300" aria-hidden="true" />
					{:else}
						<ChevronsUpDown size={14} class="shrink-0 text-sage-300" aria-hidden="true" />
					{/if}
				</button>

				{#if roleMenuOpen}
					<ul
						class="floating absolute right-3 bottom-full left-3 z-50 mb-1 max-h-[70vh] w-[300px] max-w-[calc(100vw-1.5rem)] overflow-y-auto rounded border border-line bg-panel text-ink"
						role="menu"
						aria-label="Switch role"
					>
						{#each DEMO_ROLES as demo (demo.email)}
							{@const active = demo.email === session.user.email}
							<li role="none" class="border-b border-line last:border-b-0">
								<button
									type="button"
									role="menuitemradio"
									aria-checked={active}
									class="flex w-full items-start justify-between gap-3 px-3 py-2 text-left hover:bg-sage-50 {active ? 'bg-sage-50' : ''}"
									onclick={() => pickRole(demo.email)}
								>
									<span class="min-w-0">
										<span class="block text-sm font-semibold">{demo.role}</span>
										<span class="block text-xs text-ink-2">{demo.scope}</span>
									</span>
									{#if active}<Check size={14} class="mt-1 shrink-0 text-sage-700" aria-hidden="true" />{/if}
								</button>
							</li>
						{/each}
					</ul>
				{/if}
			</div>
		{/if}
	</aside>

	<div class="flex min-w-0 flex-col">
		<header class="sticky top-0 z-30 flex h-12 items-center gap-3 border-b border-line bg-canvas/95 px-4 backdrop-blur lg:px-6">
			<button type="button" class="btn btn-ghost btn-sm -ml-2 lg:hidden" aria-label="Open navigation" onclick={() => (navOpen = true)}>
				<Menu size={18} />
			</button>
			<div class="ml-auto flex items-center gap-3">
				{#if session.status}
					<span class="hidden items-center gap-1.5 text-xs text-ink-2 sm:inline-flex" title="Fixed simulation date: all forecasts and projections are computed as of this day.">
						<CalendarClock size={14} aria-hidden="true" />
						Simulation clock
						<strong class="font-semibold text-ink">{fmtDate(session.status.simulation_date)}</strong>
					</span>
				{/if}
				<SimulatedTag />
			</div>
		</header>
		<main id="main" tabindex="-1" use:scrollableRegions class="mx-auto w-full max-w-[1480px] flex-1 px-4 py-6 outline-none lg:px-6">
			{@render children()}
		</main>
		<footer class="border-t border-line px-6 py-3 text-xs text-ink-3">
			{session.status?.data_notice ?? 'Simulated environment.'} Decision support only — no stock moves until authorised personnel approve and record the action.
		</footer>
	</div>
</div>
