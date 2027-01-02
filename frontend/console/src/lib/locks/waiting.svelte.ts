// What the catalog's answers told of a project that waits for its locks. The project's record says it only to who reads the
// project whole or manages its locks; anybody else learns it from a refusal.
import { SvelteMap } from 'svelte/reactivity';
import { projectWaits, type ApiResult } from '#lib/api/client.ts';
import { warehouseOf } from '#lib/api/identifiers.ts';

/** By warehouse, which lies in one project: the catalog's sentence, or `null` where an answer showed that it does not wait. */
const told = new SvelteMap<string, string | null>();

/** `undefined` while no answer has told. */
export const waitingSays = (id: string): string | null | undefined => told.get(warehouseOf(id));

/** Keeps what the answer to a write of the object `id` tells. */
export function hearWrite(id: string, answer: ApiResult<unknown>): void {
	if (!answer.ok && projectWaits(answer)) told.set(warehouseOf(id), answer.detail);
}

/** As `hearWrite`, for a read of a table's rows, which also tells that the project does not wait. */
export function hearRows(id: string, answer: ApiResult<unknown>): void {
	hearWrite(id, answer);
	if (answer.ok || (answer.status === 403 && !projectWaits(answer)))
		told.set(warehouseOf(id), null);
}

/** After a change of a lock, which may have ended or begun the wait. */
export const forgetWaiting = (): void => told.clear();
