import { api } from './client';
import type { FacilitySummary, Medicine, Page, Supplier } from './types';

/** Reference lists change rarely; cache them for the session (cleared on demo reset). */
let facilities: Promise<FacilitySummary[]> | null = null;
let medicines: Promise<Medicine[]> | null = null;
let suppliers: Promise<Supplier[]> | null = null;

export function getFacilities(): Promise<FacilitySummary[]> {
	facilities ??= api.get<FacilitySummary[]>('/facilities').catch((error) => {
		facilities = null;
		throw error;
	});
	return facilities;
}

export function getMedicines(): Promise<Medicine[]> {
	medicines ??= api
		.get<Page<Medicine>>('/medicines', { limit: 500 })
		.then((page) => page.items)
		.catch((error) => {
			medicines = null;
			throw error;
		});
	return medicines;
}

export function getSuppliers(): Promise<Supplier[]> {
	suppliers ??= api.get<Supplier[]>('/suppliers').catch((error) => {
		suppliers = null;
		throw error;
	});
	return suppliers;
}

export function clearLookups(): void {
	facilities = null;
	medicines = null;
	suppliers = null;
}
