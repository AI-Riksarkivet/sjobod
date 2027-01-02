// The locks a table or a namespace is under, and how the reader stands to them, as the catalog answers it.
import { warehouseOf } from '#lib/api/identifiers.ts';
import type { LabelScope, LockOnObject } from '#lib/data/labels.ts';
import { fetchObjectLabels } from '#lib/data/remote/labels.api.ts';
import { fetchWarehouse } from '#lib/data/remote/warehouses.api.ts';
import { gatesFor, type Gate } from '#lib/remote/my-permissions.svelte.ts';
import { fetchProject } from '#lib/remote/warehouses.api.ts';

/**
 * `refused`: a lock refuses the reader, who has the access that the rows take otherwise. `no access`: they lack that access,
 * and nothing tells whether the locks would let them in. `waits`: nobody is let in, because the project waits for its
 * locks. `unknown`: the catalog's answers do not tell.
 */
export type Standing = 'pending' | 'let in' | 'refused' | 'no access' | 'waits' | 'unknown';

/** Two actions of the authorization model that ask the same grant, of which a lock takes only `locked` away. */
function standing(granted: Gate, locked: Gate): Standing {
	if (granted === 'pending' || locked === 'pending') return 'pending';
	if (granted === 'unanswered' || locked === 'unanswered') return 'unknown';
	if (locked === 'allowed') return 'let in';
	return granted === 'allowed' ? 'refused' : 'no access';
}

/** Call it while a component is set up. `object` answers null while there is nothing to ask. */
export function locksOver(object: () => { kind: LabelScope; id: string } | null) {
	const read = $derived.by(() => {
		const named = object();
		return named === null ? null : fetchObjectLabels({ kind: named.kind, id: named.id });
	});
	const answer = $derived(read?.current);
	const locks = $derived<readonly LockOnObject[]>(answer?.ok ? (answer.data.locks ?? []) : []);

	const asked = (kind: LabelScope) => () => {
		const named = object();
		return named?.kind === kind && locks.length > 0 ? named : null;
	};
	const table = gatesFor(asked('table'), ['can_be_notified', 'can_read_data']);
	const namespace = gatesFor(asked('namespace'), ['can_rename_within', 'can_create_table']);

	const warehouseRead = $derived.by(() => {
		const named = object();
		return named === null ? null : fetchWarehouse(warehouseOf(named.id));
	});
	const warehouse = $derived(warehouseRead?.current);
	// A clone is kept from its readers too while the project of the table it reads waits.
	const projectReads = $derived(
		[
			...new Set([
				...(warehouse?.ok && warehouse.data.project ? [warehouse.data.project] : []),
				...locks.flatMap(({ project }) => project ?? []),
			]),
		].map((project) => fetchProject(project)),
	);
	const waits = $derived(
		projectReads.some(({ current }) => current?.ok && current.data.expected_locks?.waits),
	);

	return {
		/** Whether the catalog has answered, or there is nothing to ask. */
		get settled(): boolean {
			return read === null || answer !== undefined;
		},
		/** Whether the locks could not be read. The catalog answers 400 for an object in no project, which has none. */
		get unread(): boolean {
			return answer?.ok === false && answer.status !== 400;
		},
		get locks(): readonly LockOnObject[] {
			return locks;
		},
		get standing(): Standing {
			if (waits) return 'waits';
			return object()?.kind === 'namespace'
				? standing(namespace.of('can_rename_within'), namespace.of('can_create_table'))
				: standing(table.of('can_be_notified'), table.of('can_read_data'));
		},
	};
}
