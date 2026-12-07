<script lang="ts">
	import { onDestroy } from 'svelte';
	import { echarts, type ChartOption } from './echarts';

	interface Props {
		option: ChartOption;
		height?: number;
		label: string;
		onselect?: (params: { dataIndex: number; seriesIndex: number; name: string; data: unknown }) => void;
	}

	let { option, height = 260, label, onselect }: Props = $props();

	let element: HTMLDivElement;
	let chart: ReturnType<typeof echarts.init> | undefined;
	let observer: ResizeObserver | undefined;

	$effect(() => {
		const next = option;
		if (!chart) {
			chart = echarts.init(element, undefined, { renderer: 'svg' });
			chart.on('click', (params) => onselect?.(params as never));
			observer = new ResizeObserver(() => chart?.resize());
			observer.observe(element);
		}
		chart.setOption({ animationDuration: 250, aria: { enabled: true }, ...next }, { notMerge: true });
	});

	onDestroy(() => {
		observer?.disconnect();
		chart?.dispose();
	});
</script>

<div bind:this={element} class="w-full" style:height="{height}px" role="img" aria-label={label}></div>
