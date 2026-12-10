<script module lang="ts">
	export interface LegendItem {
		label: string;
		color: string;
		shape?: 'line' | 'rect' | 'dashed';
	}
	export interface Column {
		key: string;
		label: string;
		numeric?: boolean;
		format?: (value: unknown) => string;
	}
</script>

<script lang="ts">
	import { ChartColumn, Table2 } from '@lucide/svelte';
	import type { Snippet } from 'svelte';

	interface Props {
		title: string;
		subtitle?: string;
		legend?: LegendItem[];
		columns: Column[];
		rows: Record<string, unknown>[];
		actions?: Snippet;
		children: Snippet;
		dim?: boolean;
	}

	let { title, subtitle, legend = [], columns, rows, actions, children, dim = false }: Props = $props();
	let view = $state<'chart' | 'table'>('chart');
</script>

<section class="panel flex flex-col">
	<header class="panel-head">
		<div class="min-w-0">
			<h3 class="panel-title">{title}</h3>
			{#if subtitle}<p class="panel-sub mt-0.5">{subtitle}</p>{/if}
		</div>
		<div class="flex items-center gap-1">
			{@render actions?.()}
			<div class="flex rounded border border-line" role="group" aria-label="View as">
				<button
					type="button"
					class="btn-ghost inline-flex h-7 w-7 items-center justify-center rounded-l"
					class:bg-sunken={view === 'chart'}
					aria-pressed={view === 'chart'}
					title="Chart view"
					onclick={() => (view = 'chart')}><ChartColumn size={14} /></button
				>
				<button
					type="button"
					class="btn-ghost inline-flex h-7 w-7 items-center justify-center rounded-r border-l border-line"
					class:bg-sunken={view === 'table'}
					aria-pressed={view === 'table'}
					title="Table view"
					onclick={() => (view = 'table')}><Table2 size={14} /></button
				>
			</div>
		</div>
	</header>
	<div class="flex-1 px-3 pt-2 pb-3" class:refreshing={dim}>
		{#if legend.length > 1}
			<ul class="mb-1 flex flex-wrap gap-x-4 gap-y-1 px-1 text-xs text-ink-2" aria-label="Legend">
				{#each legend as item (item.label)}
					<li class="inline-flex items-center gap-1.5">
						{#if item.shape === 'rect'}
							<span class="inline-block h-2.5 w-2.5 rounded-[2px]" style:background={item.color}></span>
						{:else}
							<span
								class="inline-block w-4"
								style:border-top="2px {item.shape === 'dashed' ? 'dashed' : 'solid'} {item.color}"
							></span>
						{/if}
						{item.label}
					</li>
				{/each}
			</ul>
		{/if}
		{#if view === 'chart'}
			{@render children()}
		{:else}
			<div class="table-wrap max-h-80 overflow-y-auto rounded border border-line">
				<table class="table">
					<thead>
						<tr>
							{#each columns as column (column.key)}
								<th scope="col" class:num={column.numeric}>{column.label}</th>
							{/each}
						</tr>
					</thead>
					<tbody>
						{#each rows as row, index (index)}
							<tr>
								{#each columns as column (column.key)}
									<td class:num={column.numeric}>
										{column.format ? column.format(row[column.key]) : (row[column.key] ?? '—')}
									</td>
								{/each}
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{/if}
	</div>
</section>
