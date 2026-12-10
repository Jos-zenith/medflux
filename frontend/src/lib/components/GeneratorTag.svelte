<script lang="ts">
	import { Bot, Calculator } from '@lucide/svelte';

	/** Who wrote the brief's wording. The numbers always come from the deterministic engines. */
	let { generator, model = null }: { generator: string; model?: string | null } = $props();
	const ai = $derived(generator === 'LLM');
</script>

<span
	class="chip"
	style:background={ai ? 'var(--color-info-wash)' : undefined}
	style:color={ai ? 'var(--color-info)' : undefined}
	title={ai
		? 'The wording was rewritten by a language model. Every number was checked against the engine output before it was accepted.'
		: 'Written by deterministic rules from the engine’s own calculations.'}
>
	{#if ai}<Bot size={12} /> AI-written{model ? ` · ${model}` : ''}{:else}<Calculator size={12} /> Rule-based{/if}
</span>
