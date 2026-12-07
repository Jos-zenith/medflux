import adapter from '@sveltejs/adapter-static';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';

/** @type {import('@sveltejs/kit').Config} */
const config = {
	preprocess: vitePreprocess(),
	kit: {
		// Single-page application: every route is rendered in the browser against the live API.
		adapter: adapter({ fallback: 'index.html' })
	}
};

export default config;
