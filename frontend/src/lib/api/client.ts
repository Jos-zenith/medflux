/**
 * Thin client for the MedFlux API (/api/v1).
 *
 * - Bearer tokens with one silent refresh on expiry; if that fails, a new session is opened as the current demo role.
 * - Every error is normalised from the backend envelope {"error": {code, message, details}}.
 * - Sensitive writes carry an Idempotency-Key so a retried click never repeats a stock action.
 */

const BASE = (import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000/api/v1').replace(/\/$/, '');
const STORAGE_KEY = 'medflux.tokens';

export type ErrorCode =
	| 'UNAUTHORIZED'
	| 'FORBIDDEN'
	| 'NOT_FOUND'
	| 'CONFLICT'
	| 'BUSINESS_RULE_VIOLATION'
	| 'VALIDATION_FAILED'
	| 'CONCURRENT_MODIFICATION'
	| 'INTEGRITY_VIOLATION'
	| 'NETWORK'
	| 'UNKNOWN';

export class ApiError extends Error {
	constructor(
		public status: number,
		public code: ErrorCode,
		message: string,
		public details: Record<string, unknown> | null = null
	) {
		super(message);
	}

	/** Field-level messages from a VALIDATION_FAILED response, keyed by the last path segment. */
	get fieldErrors(): Record<string, string> {
		const errors = (this.details?.errors as { loc?: unknown[]; msg?: string }[] | undefined) ?? [];
		const out: Record<string, string> = {};
		for (const e of errors) {
			const key = String(e.loc?.[e.loc.length - 1] ?? '');
			if (key && e.msg) out[key] = e.msg;
		}
		return out;
	}
}

interface Tokens {
	access: string;
	refresh: string;
}

let tokens: Tokens | null = readTokens();
let refreshing: Promise<boolean> | null = null;
let recoverSession: (() => Promise<boolean>) | null = null;

function readTokens(): Tokens | null {
	if (typeof localStorage === 'undefined') return null;
	try {
		const raw = localStorage.getItem(STORAGE_KEY);
		return raw ? (JSON.parse(raw) as Tokens) : null;
	} catch {
		return null;
	}
}

export function setTokens(next: Tokens | null): void {
	tokens = next;
	if (next) localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
	else localStorage.removeItem(STORAGE_KEY);
}

export function hasTokens(): boolean {
	return tokens !== null;
}

/** Registers how to open a fresh session when the stored one can no longer be refreshed. */
export function onSessionLost(callback: () => Promise<boolean>): void {
	recoverSession = callback;
}

/** A fresh key for one user intent; reuse it when retrying that same intent. */
export function newIdempotencyKey(): string {
	return crypto.randomUUID();
}

type Params = Record<string, string | number | boolean | null | undefined | (string | number)[]>;

function buildUrl(path: string, params?: Params): string {
	const url = new URL(BASE + path);
	if (params) {
		for (const [key, value] of Object.entries(params)) {
			if (value === undefined || value === null || value === '') continue;
			if (Array.isArray(value)) value.forEach((v) => url.searchParams.append(key, String(v)));
			else url.searchParams.set(key, String(value));
		}
	}
	return url.toString();
}

async function toApiError(response: Response): Promise<ApiError> {
	let body: unknown = null;
	try {
		body = await response.json();
	} catch {
		/* non-JSON error body */
	}
	const envelope = (body as { error?: { code?: string; message?: string; details?: Record<string, unknown> } })?.error;
	if (envelope?.code) {
		return new ApiError(response.status, envelope.code as ErrorCode, envelope.message ?? 'Request failed', envelope.details ?? null);
	}
	return new ApiError(response.status, 'UNKNOWN', `Request failed (${response.status})`);
}

async function refreshTokens(): Promise<boolean> {
	if (!tokens) return false;
	refreshing ??= (async () => {
		try {
			const response = await fetch(buildUrl('/auth/refresh'), {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ refresh_token: tokens!.refresh })
			});
			if (!response.ok) return false;
			const body = (await response.json()) as { access_token: string; refresh_token: string };
			setTokens({ access: body.access_token, refresh: body.refresh_token });
			return true;
		} catch {
			return false;
		} finally {
			queueMicrotask(() => (refreshing = null));
		}
	})();
	return refreshing;
}

interface RequestOptions {
	params?: Params;
	body?: unknown;
	idempotencyKey?: string;
	auth?: boolean;
}

async function request<T>(method: string, path: string, options: RequestOptions = {}, retried = false): Promise<T> {
	const headers: Record<string, string> = { Accept: 'application/json' };
	if (options.body !== undefined) headers['Content-Type'] = 'application/json';
	if (options.idempotencyKey) headers['Idempotency-Key'] = options.idempotencyKey;
	if (options.auth !== false && tokens) headers.Authorization = `Bearer ${tokens.access}`;

	let response: Response;
	try {
		response = await fetch(buildUrl(path, options.params), {
			method,
			headers,
			body: options.body === undefined ? undefined : JSON.stringify(options.body)
		});
	} catch {
		throw new ApiError(0, 'NETWORK', `Cannot reach the MedFlux API at ${BASE}. Is the backend running?`);
	}

	if (response.status === 401 && options.auth !== false && !retried) {
		if (tokens && (await refreshTokens())) return request<T>(method, path, options, true);
		setTokens(null);
		if (await recoverSession?.()) return request<T>(method, path, options, true);
	}
	if (!response.ok) throw await toApiError(response);
	if (response.status === 204) return undefined as T;
	return (await response.json()) as T;
}

export const api = {
	base: BASE,
	get: <T>(path: string, params?: Params) => request<T>('GET', path, { params }),
	post: <T>(path: string, body?: unknown, idempotencyKey?: string) =>
		request<T>('POST', path, { body: body ?? {}, idempotencyKey }),
	patch: <T>(path: string, body: unknown, idempotencyKey?: string) => request<T>('PATCH', path, { body, idempotencyKey }),
	put: <T>(path: string, body: unknown) => request<T>('PUT', path, { body }),
	del: <T>(path: string) => request<T>('DELETE', path),
	login: (email: string, password: string) =>
		request<import('./types').TokenResponse>('POST', '/auth/login', { body: { email, password }, auth: false })
};

export function errorMessage(error: unknown): string {
	if (error instanceof ApiError) return error.message;
	if (error instanceof Error) return error.message;
	return 'Something went wrong.';
}
