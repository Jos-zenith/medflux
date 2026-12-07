<script lang="ts">
	import { ArrowRight, FlaskConical, KeyRound, LoaderCircle } from '@lucide/svelte';
	import { ApiError } from '$lib/api/client';
	import { session } from '$lib/session.svelte';

	// Demo-only accounts created by the deterministic seed (simulated environment, fictional people).
	const DEMO_PASSWORD = 'MedFlux-Demo-2026';
	const demoAccounts = [
		{ email: 'admin@medflux.demo', role: 'Network administrator', scope: 'All facilities · settings & users' },
		{ email: 'coordinator@medflux.demo', role: 'Supply coordinator', scope: 'Runs engines · proposes & completes transfers' },
		{ email: 'inventory.northfield@medflux.demo', role: 'Inventory manager', scope: 'Northfield (donor) · approves outbound transfers' },
		{ email: 'inventory.harbourview@medflux.demo', role: 'Inventory manager', scope: 'Harbourview (recipient) · records stock' },
		{ email: 'procurement@medflux.demo', role: 'Procurement officer', scope: 'Procurement runs & purchase orders' },
		{ email: 'pharmacy@medflux.demo', role: 'Pharmacy administrator', scope: 'Dispensing records & reservations' }
	];

	let email = $state('');
	let password = $state('');
	let busy = $state(false);
	let error = $state<string | null>(null);

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (busy) return;
		busy = true;
		error = null;
		try {
			await session.login(email.trim(), password);
		} catch (e) {
			error = e instanceof ApiError && e.code === 'UNAUTHORIZED' ? 'Email or password is incorrect.' : e instanceof Error ? e.message : 'Sign-in failed.';
		} finally {
			busy = false;
		}
	}

	function useAccount(account: string) {
		email = account;
		password = DEMO_PASSWORD;
		error = null;
	}
</script>

<svelte:head><title>Sign in · MedFlux</title></svelte:head>

<div class="grid min-h-screen lg:grid-cols-[1.05fr_1fr]">
	<section class="relative hidden flex-col justify-between overflow-hidden bg-sage-900 p-10 text-sage-100 lg:flex">
		<div class="flex items-center gap-2.5">
			<span class="flex h-9 w-9 items-center justify-center rounded border border-sage-500 bg-sage-700">
				<svg viewBox="0 0 32 32" width="22" height="22" aria-hidden="true"
					><path d="M7 23V9l9 8 9-8v14" fill="none" stroke="#fcfbf7" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" /></svg
				>
			</span>
			<span class="text-lg font-bold tracking-wide text-white">MedFlux</span>
		</div>
		<div class="max-w-lg">
			<p class="eyebrow mb-3 !text-sage-300">Healthcare supply intelligence</p>
			<h1 class="text-[2.1rem] leading-[1.15] font-semibold text-white">
				See shortages before they happen. Move surplus before it expires.
			</h1>
			<p class="mt-4 text-[0.95rem] text-sage-100/90">
				Forecasts, expiry exposure, constrained redistribution and procurement — every number traceable to its calculation, every
				stock movement approved by a person.
			</p>
			<ol class="mt-8 grid grid-cols-4 gap-px overflow-hidden rounded border border-sage-700 bg-sage-700 text-[0.6875rem] font-semibold tracking-wide uppercase">
				{#each ['Detect', 'Recommend', 'Approve', 'Evaluate'] as step, i (step)}
					<li class="bg-sage-900 px-3 py-2.5"><span class="text-sage-300">0{i + 1}</span> {step}</li>
				{/each}
			</ol>
		</div>
		<p class="flex items-center gap-2 text-xs text-sage-300">
			<FlaskConical size={14} /> Simulated environment. All facilities, medicines and stock are fictional; no patient data is stored.
		</p>
	</section>

	<section class="flex items-center justify-center px-4 py-10">
		<div class="w-full max-w-[420px]">
			<h2 class="text-xl font-semibold">Sign in</h2>
			<p class="mt-1 text-sm text-ink-2">Use your MedFlux account. Access is scoped by role and facility.</p>

			<form class="panel mt-5 space-y-4 p-5" onsubmit={submit} novalidate>
				<div class="field">
					<label class="label" for="email">Email</label>
					<input id="email" class="input" type="email" autocomplete="username" bind:value={email} required />
				</div>
				<div class="field">
					<label class="label" for="password">Password</label>
					<input id="password" class="input" type="password" autocomplete="current-password" bind:value={password} required />
				</div>
				{#if error}
					<p class="rounded border border-risk-critical/30 bg-risk-critical-wash px-3 py-2 text-sm text-risk-critical-ink" role="alert">{error}</p>
				{/if}
				<button type="submit" class="btn btn-primary w-full" disabled={busy || !email || !password}>
					{#if busy}<LoaderCircle size={15} class="animate-spin" /> Signing in…{:else}Sign in <ArrowRight size={15} />{/if}
				</button>
			</form>

			<div class="mt-6">
				<p class="eyebrow flex items-center gap-1.5"><KeyRound size={12} /> Demo accounts · simulated environment</p>
				<p class="mt-1 text-xs text-ink-2">
					Password for every demo account: <code class="code rounded bg-sunken px-1 py-0.5 text-ink">{DEMO_PASSWORD}</code>
				</p>
				<ul class="mt-2 divide-y divide-line overflow-hidden rounded border border-line bg-panel">
					{#each demoAccounts as account (account.email)}
						<li>
							<button
								type="button"
								class="flex w-full items-center justify-between gap-3 px-3 py-2 text-left hover:bg-sage-50"
								onclick={() => useAccount(account.email)}
							>
								<span class="min-w-0">
									<span class="block text-sm font-semibold">{account.role}</span>
									<span class="block truncate text-xs text-ink-2">{account.scope}</span>
								</span>
								<span class="code hidden shrink-0 sm:block">{account.email.split('@')[0]}</span>
							</button>
						</li>
					{/each}
				</ul>
			</div>
		</div>
	</section>
</div>
