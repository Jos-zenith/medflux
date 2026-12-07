import { createToaster } from '@ark-ui/svelte/toast';
import { errorMessage } from '$lib/api/client';

export const toaster = createToaster({ placement: 'bottom-end', overlap: false, gap: 10, max: 4 });

export const notify = {
	success: (title: string, description?: string) => toaster.create({ title, description, type: 'success', duration: 5000 }),
	info: (title: string, description?: string) => toaster.create({ title, description, type: 'info', duration: 5000 }),
	error: (title: string, error: unknown) =>
		toaster.create({ title, description: errorMessage(error), type: 'error', duration: 9000 })
};
