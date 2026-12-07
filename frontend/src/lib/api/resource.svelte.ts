import { ApiError, errorMessage } from './client';

/**
 * Loads one API resource and keeps the previous result on screen while it refetches
 * (views dim instead of flashing a skeleton). Out-of-order responses are discarded.
 */
export class Resource<T> {
	data = $state<T | undefined>(undefined);
	error = $state<string | null>(null);
	errorCode = $state<string | null>(null);
	loading = $state(false);
	#sequence = 0;

	constructor(private fetcher: () => Promise<T>) {}

	get initialLoading(): boolean {
		return this.loading && this.data === undefined;
	}

	get refreshing(): boolean {
		return this.loading && this.data !== undefined;
	}

	async load(): Promise<void> {
		const sequence = ++this.#sequence;
		const request = this.fetcher();
		this.loading = true;
		try {
			const result = await request;
			if (sequence !== this.#sequence) return;
			this.data = result;
			this.error = null;
			this.errorCode = null;
		} catch (error) {
			if (sequence !== this.#sequence) return;
			this.error = errorMessage(error);
			this.errorCode = error instanceof ApiError ? error.code : null;
		} finally {
			if (sequence === this.#sequence) this.loading = false;
		}
	}
}
