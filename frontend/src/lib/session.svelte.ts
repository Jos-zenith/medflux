import { api, errorMessage, hasTokens, onSessionLost, setTokens } from '$lib/api/client';
import type { SystemStatus, User } from '$lib/api/types';
import { DEFAULT_ROLE_EMAIL, DEMO_PASSWORD, DEMO_ROLES } from '$lib/demo-roles';

const ROLE_KEY = 'medflux.role';

function readRole(): string {
	try {
		const stored = typeof localStorage === 'undefined' ? null : localStorage.getItem(ROLE_KEY);
		return DEMO_ROLES.some((r) => r.email === stored) ? (stored as string) : DEFAULT_ROLE_EMAIL;
	} catch {
		return DEFAULT_ROLE_EMAIL;
	}
}

export const PERMISSIONS = {
	INVENTORY_READ: 'inventory:read',
	INVENTORY_WRITE: 'inventory:write',
	CONSUMPTION_WRITE: 'consumption:write',
	INTELLIGENCE_RUN: 'intelligence:run',
	TRANSFER_CREATE: 'transfer:create',
	TRANSFER_APPROVE: 'transfer:approve',
	TRANSFER_COMPLETE: 'transfer:complete',
	PROCUREMENT_RUN: 'procurement:run',
	PROCUREMENT_ORDER: 'procurement:order',
	SIMULATION_RUN: 'simulation:run',
	SIMULATION_RESET: 'simulation:reset',
	SETTINGS_MANAGE: 'settings:manage',
	USERS_MANAGE: 'users:manage',
	AUDIT_READ: 'audit:read',
	FACILITY_MANAGE: 'facility:manage',
	CATALOGUE_MANAGE: 'catalogue:manage'
} as const;

class Session {
	user = $state<User | null>(null);
	status = $state<SystemStatus | null>(null);
	ready = $state(false);
	/** Set when the app could not open a session (normally: the API is unreachable). */
	error = $state<string | null>(null);
	/** True while a role switch is in flight. */
	switching = $state(false);
	/** Bumped after any write that changes inventory, so open views can refetch. */
	revision = $state(0);

	/** The demo role the app is viewed as; remembered between visits. */
	private activeEmail = readRole();
	private recovering: Promise<boolean> | null = null;

	async init(): Promise<void> {
		onSessionLost(() => this.recover());
		await this.connect();
	}

	/** Opens the app as the remembered role, reusing stored tokens when they already belong to it. */
	async connect(): Promise<void> {
		this.error = null;
		this.ready = false;
		try {
			if (hasTokens()) {
				try {
					const user = await api.get<User>('/auth/me');
					if (user.email === this.activeEmail) this.user = user;
				} catch {
					/* stale tokens: open a fresh session below */
				}
			}
			if (!this.user) await this.signInAs(this.activeEmail);
			this.status = await api.get<SystemStatus>('/system/status');
		} catch (e) {
			this.user = null;
			this.error = errorMessage(e);
		} finally {
			this.ready = true;
		}
	}

	/** Re-opens a session as the current role when the stored one expired for good. */
	private recover(): Promise<boolean> {
		this.recovering ??= this.signInAs(this.activeEmail)
			.then(() => true)
			.catch(() => false)
			.finally(() => queueMicrotask(() => (this.recovering = null)));
		return this.recovering;
	}

	private async signInAs(email: string): Promise<void> {
		const response = await api.login(email, DEMO_PASSWORD);
		setTokens({ access: response.access_token, refresh: response.refresh_token });
		this.user = response.user;
	}

	/** Switches the app to another demo role; open views refetch under the new role's permissions. */
	async switchRole(email: string): Promise<void> {
		if (this.switching || email === this.user?.email) return;
		this.switching = true;
		try {
			await this.signInAs(email);
			this.activeEmail = email;
			try {
				localStorage.setItem(ROLE_KEY, email);
			} catch {
				/* storage unavailable: the role just won't be remembered */
			}
			this.touch();
		} finally {
			this.switching = false;
		}
	}

	can(permission: string): boolean {
		return this.user?.permissions.includes(permission) ?? false;
	}

	/** Facility-bound staff may only write for their own facility. */
	canWriteFor(permission: string, facilityId: number): boolean {
		if (!this.can(permission)) return false;
		return this.user?.facility_id == null || this.user.facility_id === facilityId;
	}

	async refreshStatus(): Promise<void> {
		this.status = await api.get<SystemStatus>('/system/status');
	}

	touch(): void {
		this.revision += 1;
	}
}

export const session = new Session();
