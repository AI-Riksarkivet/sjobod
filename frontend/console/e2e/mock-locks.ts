// The lock endpoints of the mock catalog, with state per bearer. They refuse what the catalog refuses, in its words.
//
// `POST /__mock/locks` sets the state of one project: `{bearer, project, locks?, managers?, manages?, appoints?}`. `manages`
// says whether the bearer is a lock manager there, and `appoints` whether it may appoint them.

import type { components } from '../src/lib/api/generated/catalog';
import { definitionsOf, problem } from './mock-labels';

type Wire = components['schemas'];
type Lock = Wire['Lock'];
type Place = Wire['LockPlace'];
type Holder = Wire['ClearedHolder'];

export type LockSeed = {
	name: string;
	description?: string;
	managed_by?: 'git';
	places?: (Pick<Place, 'kind' | 'id'> & Partial<Place>)[];
	cleared?: (Pick<Holder, 'principal'> & Partial<Holder>)[];
	upkeep?: (Pick<Holder, 'principal'> & Partial<Holder>)[];
};
export type LocksSeed = {
	project: string;
	locks?: LockSeed[];
	managers?: (Pick<Holder, 'principal'> & Partial<Holder>)[];
	manages?: boolean;
	appoints?: boolean;
};

type World = {
	project: string;
	locks: Lock[];
	managers: Wire['LockHolder'][];
	manages: boolean;
	appoints: boolean;
};

const CHANGED = { changed_by: 'dex~carol', changed_at: '2026-12-20T09:00:00Z' };

const worlds = new Map<string, World>();

const definition = (
	project: string,
	{ name, description, managed_by }: Pick<LockSeed, 'name' | 'description' | 'managed_by'>,
): Wire['LabelDefinition'] => ({
	uuid: `uuid-lock-${project}-${name}`,
	project,
	name,
	description: description ?? null,
	scope: ['namespace', 'table'],
	kind: 'marker',
	defined_by: CHANGED.changed_by,
	defined_at: CHANGED.changed_at,
	locked: true,
	...(managed_by ? { managed_by } : {}),
});

const held = (holder: Pick<Holder, 'principal'> & Partial<Holder>): Holder => ({
	...CHANGED,
	state: 'held',
	...holder,
});

const inGit = (what: string): Response =>
	problem(
		403,
		15,
		`${what} is declared in git. Change its declaration in git; a door admits only the identity that reconciles it.`,
	);

/** `of` without the one whose principal is `gone`, or the refusal where git declares them. */
function without<H extends Wire['LockHolder']>(of: H[], gone: string): H[] | Response {
	const row = of.find(({ principal }) => principal === gone);
	return row?.managed_by === 'git'
		? inGit(`${gone}'s place at the lock`)
		: of.filter((other) => other !== row);
}

/** `null` when `url` is not about a lock. */
export async function lockDoor(req: Request, url: URL, bearer: string): Promise<Response | null> {
	if (url.pathname === '/__mock/locks' && req.method === 'POST') {
		const set = (await req.json()) as LocksSeed & { bearer: string };
		worlds.set(set.bearer, {
			project: set.project,
			locks: (set.locks ?? []).map((lock) => ({
				definition: definition(set.project, lock),
				places: (lock.places ?? []).map((place) => ({
					...CHANGED,
					state: 'locked',
					trashed: false,
					...(place.kind === 'namespace' ? { exists: true } : {}),
					...place,
				})),
				cleared: (lock.cleared ?? []).map(held),
				upkeep: (lock.upkeep ?? []).map(held),
			})),
			managers: (set.managers ?? []).map(held),
			manages: set.manages ?? false,
			appoints: set.appoints ?? false,
		});
		return Response.json({ ok: true });
	}

	const world = worlds.get(bearer);
	const at = /^\/management\/v1\/projects\/([^/]+)\/(.+)$/.exec(url.pathname);
	if (world === undefined || at === null || decodeURIComponent(at[1]!) !== world.project)
		return null;
	const path = at[2]!.split('/').map(decodeURIComponent);
	const body = (await req
		.clone()
		.json()
		.catch(() => ({}))) as Record<string, unknown>;
	const { project } = world;
	const labels = () => definitionsOf(bearer, project);
	const find = (name: unknown) => world.locks.find((lock) => lock.definition.name === name);

	if (path[0] === 'labels') {
		if (path.length === 1 && req.method === 'GET')
			return Response.json([...labels(), ...world.locks.map((lock) => lock.definition)]);
		if (path[1] === 'define' && body.locked === true) {
			if (!world.manages) return problem(403, 15, `you may not change '${String(body.name)}'`);
			const name = String(body.name);
			const from = body.renamed_from ?? name;
			if (labels().some((label) => label.name === name))
				return from === name
					? problem(400, 13, `'${name}' is a label and stays one; define another name`)
					: problem(409, 2, `project '${project}' already defines a label named '${name}'`);
			const stands = find(from);
			const defined = {
				...(stands?.definition ?? definition(project, { name })),
				name,
				description: typeof body.description === 'string' ? body.description : null,
			};
			if (stands) stands.definition = defined;
			else world.locks.push({ definition: defined, places: [], cleared: [], upkeep: [] });
			return Response.json(defined);
		}
		const ended = find(path[1]);
		if (path[2] !== 'delete' || ended === undefined) return null;
		if (ended.places.length > 0)
			return problem(
				409,
				3,
				`lock '${path[1]}' lies in ${ended.places.length} place(s) (${ended.places.map(({ id }) => id).join(', ')}); lift it from each first`,
			);
		world.locks = world.locks.filter((lock) => lock !== ended);
		return Response.json(ended.definition);
	}

	if (path[0] === 'lock-managers') {
		const principal = String(body.principal);
		if (req.method !== 'GET' && !world.appoints) return problem(403, 15, 'forbidden');
		if (!world.manages && !world.appoints) return problem(403, 15, 'forbidden');
		if (req.method === 'PUT') world.managers.push(held({ principal }));
		if (req.method === 'DELETE') {
			if (world.managers.length === 1 && world.locks.some((lock) => lock.places.length > 0))
				return problem(
					409,
					14,
					`${principal} is the last lock manager of project '${project}', in which a lock lies; appoint another first`,
				);
			const left = without(world.managers, principal);
			if (left instanceof Response) return left;
			world.managers = left;
		}
		return Response.json({ project, managers: world.managers });
	}

	if (path[0] !== 'locks') return null;
	if (!world.manages)
		return problem(
			403,
			15,
			`only a lock manager of project '${project}' may do this to a lock of it`,
		);
	const lock = find(path[1]);
	if (lock === undefined) return problem(404, 1, `lock not found: ${path[1]}`);
	if (path[2] === 'places') {
		const { kind, id, trashed = false } = body as Pick<Place, 'kind' | 'id'> & Partial<Place>;
		const place = lock.places.find(
			(one) => one.kind === kind && one.id === id && one.trashed === trashed,
		);
		if (req.method === 'PUT' && !place)
			lock.places.push({
				...CHANGED,
				kind,
				id,
				trashed: false,
				state: 'locked',
				...(kind === 'namespace' ? { exists: true } : {}),
			});
		if (req.method === 'DELETE') {
			if (place?.managed_by === 'git') return inGit('this place of the lock');
			lock.places = lock.places.filter((one) => one !== place);
		}
	}
	if (path[2] === 'holders') {
		const role = body.role as 'cleared' | 'upkeep';
		const principal = String(body.principal);
		const left = without(lock[role], principal);
		if (left instanceof Response) return left;
		const ends = typeof body.ends_at === 'string' ? { ends_at: body.ends_at } : {};
		lock[role] = req.method === 'PUT' ? [...left, held({ principal, ...ends })] : left;
	}
	return Response.json(lock);
}
