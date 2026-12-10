/**
 * The demo roles the app can be viewed as.
 *
 * There is no sign-in screen: picking a role opens a session as the matching seeded demo account. These are
 * fictional users on a simulated database (see `backend/app/seed`), and the password is the published demo one.
 */
export const DEMO_PASSWORD = 'MedFlux-Demo-2026';

export interface DemoRole {
	email: string;
	/** Role name shown in the switcher; matches the `role_name` the API reports for this account. */
	role: string;
	/** What this role can do, in a few words. */
	scope: string;
}

export const DEMO_ROLES: readonly DemoRole[] = [
	{ email: 'coordinator@medflux.demo', role: 'Supply-chain coordinator', scope: 'Runs engines · proposes & completes transfers' },
	{ email: 'inventory.northfield@medflux.demo', role: 'Hospital inventory manager', scope: 'Northfield (donor) · approves outbound transfers' },
	{ email: 'inventory.harbourview@medflux.demo', role: 'Hospital inventory manager', scope: 'Harbourview (recipient) · records stock' },
	{ email: 'procurement@medflux.demo', role: 'Procurement officer', scope: 'Procurement runs & purchase orders' },
	{ email: 'pharmacy@medflux.demo', role: 'Pharmacy administrator', scope: 'Dispensing records & reservations' },
	{ email: 'admin@medflux.demo', role: 'Network administrator', scope: 'All facilities · settings & users' }
];

/** The role the app opens as: the one the demo walk-through starts with. */
export const DEFAULT_ROLE_EMAIL = DEMO_ROLES[0].email;
