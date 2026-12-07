import { api, hasTokens, onSessionEnd, setTokens } from '$lib/api/client';
import type { SystemStatus, User } from '$lib/api/types';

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
	/** Bumped after any write that changes inventory, so open views can refetch. */
	revision = $state(0);

	async init(): Promise<void> {
		onSessionEnd(() => {
			this.user = null;
		});
		if (hasTokens()) {
			try {
				const [user, status] = await Promise.all([api.get<User>('/auth/me'), api.get<SystemStatus>('/system/status')]);
				this.user = user;
				this.status = status;
			} catch {
				setTokens(null);
				this.user = null;
			}
		}
		this.ready = true;
	}

	async login(email: string, password: string): Promise<void> {
		const response = await api.login(email, password);
		setTokens({ access: response.access_token, refresh: response.refresh_token });
		this.user = response.user;
		this.status = await api.get<SystemStatus>('/system/status');
	}

	logout(): void {
		setTokens(null);
		this.user = null;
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
