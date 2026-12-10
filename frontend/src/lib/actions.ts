/**
 * Svelte action for a layout container: every `.table-wrap` inside it that is wider (or taller) than its box
 * becomes keyboard-focusable, so people who cannot use a pointer can still scroll wide tables (WCAG 2.1.1).
 * Regions that fit are left out of the tab order, so there are no pointless tab stops.
 */
export function scrollableRegions(node: HTMLElement) {
	let frame = 0;

	const update = () => {
		frame = 0;
		for (const region of node.querySelectorAll<HTMLElement>('.table-wrap')) {
			const overflowing = region.scrollWidth > region.clientWidth + 1 || region.scrollHeight > region.clientHeight + 1;
			if (overflowing && !region.hasAttribute('tabindex')) region.setAttribute('tabindex', '0');
			else if (!overflowing && region.getAttribute('tabindex') === '0') region.removeAttribute('tabindex');
		}
	};
	const schedule = () => {
		if (!frame) frame = requestAnimationFrame(update);
	};

	// Content changes (tables appear and grow as data loads) and resizes; attribute changes are not observed,
	// so toggling tabindex above cannot retrigger this.
	const mutations = new MutationObserver(schedule);
	mutations.observe(node, { childList: true, subtree: true });
	const resizes = new ResizeObserver(schedule);
	resizes.observe(node);
	schedule();

	return {
		destroy() {
			mutations.disconnect();
			resizes.disconnect();
			if (frame) cancelAnimationFrame(frame);
		}
	};
}
