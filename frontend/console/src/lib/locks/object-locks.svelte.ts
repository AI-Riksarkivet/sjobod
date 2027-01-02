// The locks a table or a namespace is under, and how the reader stands to them, as the catalog answers it.
import { warehouseOf } from '#lib/api/identifiers.ts';
import type { LabelScope, LockOnObject } from '#lib/data/labels.ts';
import { fetchObjectLabels } from '#lib/data/remote/labels.api.ts';
import { fetchWarehouse } from '#lib/data/remote/warehouses.api.ts';
import { gatesFor, type Gate } from '#lib/remote/my-permissions.svelte.ts';
import { fetchProject } from '#lib/remote/warehouses.api.ts';
import { waitingSays } from './waiting.svelte.ts';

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

/** Call it while a component is set up. `object` answers null while there is nothing to ask. The reader's standing is asked
 *  where a lock is listed, and with `always` where none is, since a project that waits for its locks is no listed lock. */
export function locksOver(
	object: () => { kind: LabelScope; id: string } | null,
	{ always = false }: { always?: boolean } = {},
) {
	const read = $derived.by(() => {
		const named = object();
		return named === null ? null : fetchObjectLabels({ kind: named.kind, id: named.id });
	});
	const answer = $derived(read?.current);
	const locks = $derived<readonly LockOnObject[]>(answer?.ok ? (answer.data.locks ?? []) : []);

	const asked = (kind: LabelScope) => () => {
		const named = object();
		return named?.kind === kind && (always || locks.length > 0) ? named : null;
	};
	const table = gatesFor(asked('table'), ['can_be_notified', 'can_read_data']);
	const namespace = gatesFor(asked('namespace'), ['can_rename_within', 'can_create_table']);

	const warehouseRead = $derived.by(() => {
		const named = object();
		return named === null ? null : fetchWarehouse(warehouseOf(named.id));
	});
	const warehouse = $derived(warehouseRead?.current);
	const own = $derived(warehouse?.ok ? (warehouse.data.project ?? null) : null);
	// A clone is kept from its readers too while the project of the table it reads waits.
	const projects = $derived(
		[
			...new Set([
				...(own === null ? [] : [own]),
				...locks.flatMap(({ project }) => project ?? []),
			]),
		].map((project) => ({ project, read: fetchProject(project) })),
	);
	const waits = $derived(
		projects.some(({ read: { current } }) => current?.ok && current.data.expected_locks?.waits),
	);
	const said = $derived.by(() => {
		const named = object();
		return named === null ? undefined : waitingSays(named.id);
	});
	const mayWait = $derived(
		locks.some(({ project }) => !project) ||
			projects.some(
				({ project, read: { current } }) =>
					current !== undefined &&
					!(current.ok && current.data.expected_locks) &&
					!(project === own && said === null),
			),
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
		/** The catalog's own sentence, where a refusal told the reader that the project waits. */
		get waitingSays(): string | null {
			return said ?? null;
		},
		/** Whether a project's record told the reader that it waits, which a banner then says on its pages. */
		get onRecord(): boolean {
			return waits;
		},
		/** Whether a project in question may be waiting without the reader being told, so that being let in may not be
		 *  enough. */
		get mayWait(): boolean {
			return mayWait;
		},
		get standing(): Standing {
			if (waits || said) return 'waits';
			return object()?.kind === 'namespace'
				? standing(namespace.of('can_rename_within'), namespace.of('can_create_table'))
				: standing(table.of('can_be_notified'), table.of('can_read_data'));
		},
	};
}
