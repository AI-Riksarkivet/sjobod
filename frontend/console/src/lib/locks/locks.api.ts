// The locks of a project: where each lies, whom it lets in, and who may change that. The names and descriptions of the
// locks are among the project's label definitions (`fetchLabelDefinitions`), which every member may read; all else here is
// for the project's lock managers, and the managers themselves for the estate admin too.

import * as v from 'valibot';
import type { ApiResult } from '#lib/api/client.ts';
import type { components } from '#lib/api/generated/catalog.ts';
import { mirrors } from '#lib/api/mirrors.ts';
import { catalogPath } from '#lib/catalog-trail.ts';
import { LabelDefinitionSchema, type LabelDefinition } from '#lib/data/labels.ts';
import { fetchLabelDefinitions, fetchObjectLabels } from '#lib/data/remote/labels.api.ts';
import { catalogJSON, parsed } from '#lib/doors.ts';
import { command, query } from '#lib/reads.svelte.ts';
import { readEveryRightAgain } from '#lib/remote/my-permissions.svelte.ts';
import { fetchProject } from '#lib/remote/warehouses.api.ts';
import { forgetWaiting } from './waiting.svelte.ts';

type Wire = components['schemas'];

const enc = encodeURIComponent;

/** A change, and whether git declares what it made. */
const CHANGED = {
	managed_by: v.optional(v.nullable(v.literal('git'))),
	changed_by: v.string(),
	changed_at: v.string(),
};

const HOLDER = {
	principal: v.string(),
	state: v.picklist(['adding', 'held', 'removing']),
	...CHANGED,
};
const LockHolderSchema = mirrors<Wire['LockHolder']>()(v.object(HOLDER));
const ClearedHolderSchema = mirrors<Wire['ClearedHolder']>()(
	v.object({ ...HOLDER, ends_at: v.optional(v.nullable(v.string())) }),
);
/** Somebody a lock lets in or names for upkeep, or a lock manager. Only who is let in has an end. */
export type LockHolder = v.InferOutput<typeof ClearedHolderSchema>;

const PLACE_KINDS = ['namespace', 'table', 'location'] as const;
const LockPlaceSchema = mirrors<Wire['LockPlace']>()(
	v.object({
		/** A `location` is the files that a locked table left, and its `id` their address. */
		kind: v.picklist(PLACE_KINDS),
		id: v.string(),
		trashed: v.boolean(),
		state: v.picklist(['locking', 'locked', 'unlocking']),
		/** Of a namespace: a lock can lie on one that is not made yet. Absent where it is not known. */
		exists: v.optional(v.nullable(v.boolean())),
		...CHANGED,
	}),
);
export type LockPlace = v.InferOutput<typeof LockPlaceSchema>;

const LockSchema = mirrors<Wire['Lock']>()(
	v.object({
		definition: LabelDefinitionSchema,
		places: v.array(LockPlaceSchema),
		cleared: v.array(ClearedHolderSchema),
		upkeep: v.array(LockHolderSchema),
	}),
);
export type Lock = v.InferOutput<typeof LockSchema>;

const LockManagersSchema = mirrors<Wire['LockManagers']>()(
	v.object({ project: v.string(), managers: v.array(LockHolderSchema) }),
);

const OneLock = { project: v.string(), name: v.string() };

const lockPath = (project: string, name: string): string =>
	`/management/v1/projects/${enc(project)}/locks/${enc(name)}`;
const managersPath = (project: string): string =>
	`/management/v1/projects/${enc(project)}/lock-managers`;
const sent = (method: 'PUT' | 'POST' | 'DELETE', body?: object): RequestInit => ({
	method,
	...(body === undefined ? {} : { body: JSON.stringify(body) }),
});

/** Needs `can_define_lock` on the project; the catalog refuses anybody else and keeps a record of it. */
export const fetchLock = query(
	v.object(OneLock),
	async ({ project, name }): Promise<ApiResult<Lock>> =>
		parsed(await catalogJSON(lockPath(project, name)), LockSchema),
);

/** Open to the project's lock managers and to the estate admin. */
export const fetchLockManagers = query(
	v.string(),
	async (project): Promise<ApiResult<LockHolder[]>> => {
		const result = parsed(await catalogJSON(managersPath(project)), LockManagersSchema);
		return result.ok ? { ok: true, data: result.data.managers } : result;
	},
);

/** Each of these writes can change what the reader may do, and whether the project waits for a lock, which its record says. */
function reachChanged(project: string): void {
	readEveryRightAgain();
	forgetWaiting();
	fetchProject.refreshIfRead(project);
}

function locksChanged(project: string, name?: string): void {
	if (name === undefined) fetchLockManagers.refreshIfRead(project);
	else fetchLock.refreshIfRead({ project, name });
	reachChanged(project);
}

/** Defines a lock, or changes the description of the one that stands; with `renamed_from`, renames that one. */
export const defineLock = command(
	({ project, name, renamed_from }) =>
		renamed_from
			? `Rename lock ${renamed_from} to ${name} in project ${project}`
			: `Define lock ${name} in project ${project}`,
	v.object({
		...OneLock,
		description: v.nullable(v.string()),
		renamed_from: v.optional(v.string()),
	}),
	async ({ project, ...lock }): Promise<ApiResult<LabelDefinition>> => {
		const result = parsed(
			await catalogJSON(
				`/management/v1/projects/${enc(project)}/labels/define`,
				sent('POST', { ...lock, kind: 'marker', scope: ['namespace', 'table'], locked: true }),
			),
			LabelDefinitionSchema,
		);
		fetchLabelDefinitions.refreshIfRead(project);
		locksChanged(project, lock.name);
		return result;
	},
);

/** The catalog answers 409 while the lock lies anywhere, the trash included. */
export const deleteLock = command(
	({ project, name }) => `Delete lock ${name} in project ${project}`,
	v.object(OneLock),
	async ({ project, name }): Promise<ApiResult<LabelDefinition>> => {
		const result = parsed(
			await catalogJSON(
				`/management/v1/projects/${enc(project)}/labels/${enc(name)}/delete`,
				sent('POST'),
			),
			LabelDefinitionSchema,
		);
		fetchLabelDefinitions.refreshIfRead(project);
		reachChanged(project);
		return result;
	},
);

/** Writes to a door of one lock, which answers the lock. */
async function changeLock(
	{ project, name }: { project: string; name: string },
	door: 'places' | 'holders',
	init: RequestInit,
): Promise<ApiResult<Lock>> {
	const result = parsed(await catalogJSON(`${lockPath(project, name)}/${door}`, init), LockSchema);
	locksChanged(project, name);
	// A lock reaches what lies beneath its place, and a shallow clone that reads files of it.
	if (door === 'places') fetchObjectLabels.refreshEveryRead();
	return result;
}

/** Locks a table, or a namespace with everything in it. */
export const placeLock = command(
	({ name, kind, id }) => `Lock ${kind} ${catalogPath(id)} with ${name}`,
	v.object({ ...OneLock, kind: v.picklist(['namespace', 'table']), id: v.string() }),
	({ kind, id, ...lock }) => changeLock(lock, 'places', sent('PUT', { kind, id })),
);

/** `trashed` lifts it from every table of the name in the trash. */
export const liftLock = command(
	({ name, kind, id }) =>
		`Lift lock ${name} from ${kind === 'location' ? `the files at ${id}` : `${kind} ${catalogPath(id)}`}`,
	v.object({ ...OneLock, kind: v.picklist(PLACE_KINDS), id: v.string(), trashed: v.boolean() }),
	({ kind, id, trashed, ...lock }) =>
		changeLock(lock, 'places', sent('DELETE', { kind, id, trashed })),
);

const HOLDER_ROLES = ['cleared', 'upkeep'] as const;
export type HolderRole = (typeof HOLDER_ROLES)[number];
const OneHolder = { ...OneLock, role: v.picklist(HOLDER_ROLES), principal: v.string() };

const atTheLock = (role: HolderRole, name: string): string =>
	role === 'cleared' ? `past lock ${name}` : `for the upkeep of lock ${name}`;

/** Lets a person or an account past the lock, until `ends_at` where it is given, or names an account for upkeep. Once more
 *  with another end moves the end. */
export const letIn = command(
	({ name, role, principal }) => ({
		text: `Let somebody in ${atTheLock(role, name)}`,
		principals: [principal],
	}),
	v.object({ ...OneHolder, ends_at: v.optional(v.string()) }),
	({ role, principal, ends_at, ...lock }) =>
		changeLock(lock, 'holders', sent('PUT', { role, principal, ends_at })),
);

export const letGo = command(
	({ name, role, principal }) => ({
		text: `Let somebody no longer in ${atTheLock(role, name)}`,
		principals: [principal],
	}),
	v.object(OneHolder),
	({ role, principal, ...lock }) =>
		changeLock(lock, 'holders', sent('DELETE', { role, principal })),
);

const OneManager = v.object({ project: v.string(), principal: v.string() });

async function changeManagers(
	{ project, principal }: v.InferOutput<typeof OneManager>,
	method: 'PUT' | 'DELETE',
): Promise<ApiResult<unknown>> {
	const result = parsed(
		await catalogJSON(managersPath(project), sent(method, { principal })),
		LockManagersSchema,
	);
	locksChanged(project);
	return result;
}

/** Needs the estate admin. */
export const appointLockManager = command(
	({ project, principal }) => ({
		text: `Appoint a lock manager of project ${project}`,
		principals: [principal],
	}),
	OneManager,
	(manager) => changeManagers(manager, 'PUT'),
);

/** Needs the estate admin. The catalog answers 409 for the last one while a lock lies somewhere in the project. */
export const removeLockManager = command(
	({ project, principal }) => ({
		text: `Remove a lock manager of project ${project}`,
		principals: [principal],
	}),
	OneManager,
	(manager) => changeManagers(manager, 'DELETE'),
);
