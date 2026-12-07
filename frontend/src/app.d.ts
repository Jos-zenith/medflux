// See https://svelte.dev/docs/kit/types#app.d.ts
declare global {
	namespace App {}
}

interface ImportMetaEnv {
	readonly VITE_API_BASE_URL?: string;
}

export {};
