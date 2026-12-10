import { redirect } from '@sveltejs/kit';

// There is no sign-in: MedFlux opens straight into the app and roles are switched from the sidebar.
// This route only exists so old /login links and bookmarks still land somewhere useful.
export function load() {
	redirect(307, '/dashboard');
}
