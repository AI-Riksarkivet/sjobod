// How a lock's places and the people it names are said.
import { leafSegment } from '#lib/api/identifiers.ts';
import { catalogPath } from '#lib/catalog-trail.ts';
import type { LabelScope, LockOnObject } from '#lib/data/labels.ts';
import type { Lock, LockHolder, LockPlace } from './locks.api.ts';

export const LOCK_IN_GIT_REASON = 'It is changed in git. The catalog refuses a change made here.';

export const AND = new Intl.ListFormat('en-GB', { type: 'conjunction' });

/** What is said beside a name; `tone` where it needs to be noticed. */
type Said = { words: string; tone: 'quiet' | 'warning' };

const quiet = (words: string): Said => ({ words, tone: 'quiet' });
const warning = (words: string): Said => ({ words, tone: 'warning' });

const LAST_SEGMENT = /([^/]+)\/*$/;

/** A place's own name, to type before the lock is lifted from it. */
export const placeName = ({ kind, id }: Pick<LockPlace, 'kind' | 'id'>): string =>
	kind === 'location' ? (LAST_SEGMENT.exec(id)?.[1] ?? id) : leafSegment(id);

/** A place in full. */
export const placePath = ({ kind, id }: Pick<LockPlace, 'kind' | 'id'>): string =>
	kind === 'location' ? id : catalogPath(id);

/** Whether the place has a page to open. */
export const opens = ({ kind, trashed, exists }: LockPlace): boolean =>
	kind !== 'location' && !trashed && exists !== false;

/** How far a change of a place has come, where it is not done. */
export function changeSays(state: LockOnObject['state']): string | null {
	if (state === 'locking') return 'Being locked';
	if (state === 'unlocking') return 'Being lifted, and locked until then';
	return null;
}

/** What a place is beside its name, and how far a change of it has come. */
export function placeSays({ kind, trashed, state, exists }: LockPlace): Said[] {
	const about =
		kind === 'location'
			? [quiet('Files of a locked table that is gone')]
			: trashed
				? [quiet('In the trash')]
				: exists === false
					? [quiet('Not made yet: it is locked as soon as it is')]
					: kind === 'namespace'
						? [quiet('and everything in it')]
						: [];
	const change = changeSays(state);
	return change === null ? about : [...about, warning(change)];
}

const DAY_MS = 86_400_000;
const SOON_MS = 3 * DAY_MS;

/** What needs to be noticed of somebody a lock names, or of a lock manager. Only the `cleared` are let in. */
export function holderSays({ state, ends_at }: LockHolder, cleared: boolean): Said | null {
	if (state === 'adding') return warning(cleared ? 'Being let in' : 'Being added');
	if (state === 'removing') return warning('Being removed');
	if (!ends_at) return null;
	const left = Date.parse(ends_at) - Date.now();
	if (left <= 0) return quiet('Ended');
	return left < SOON_MS ? warning('Ends soon') : null;
}

/** Whether the catalog is still finishing a change of it. */
export const unsettled = ({ places, cleared, upkeep }: Lock): boolean =>
	places.some(({ state }) => state !== 'locked') ||
	[...cleared, ...upkeep].some(({ state }) => state !== 'held');

/** Why a lock that the project expects does not stand. `lock` and `managers` are `undefined` where the reader may not read
 *  them. */
export function missingBecause(
	defined: boolean,
	lock: Lock | undefined,
	managers: readonly LockHolder[] | undefined,
): string {
	if (!defined) return 'It is not made yet.';
	if (managers !== undefined && !managers.some(({ state }) => state === 'held'))
		return 'The project has no lock manager.';
	if (lock === undefined)
		return managers === undefined
			? 'The project has no lock manager, or the lock does not lie everywhere it has to yet.'
			: 'It does not lie everywhere it has to yet.';
	if (lock.places.length === 0) return 'It lies nowhere yet.';
	if (lock.places.every(({ state }) => state !== 'locked')) return 'It is being placed.';
	return 'It does not lie yet on every namespace that git names for it.';
}

const WHERE: Readonly<Record<LockOnObject['lies'], (kind: LabelScope) => string>> = {
	own: (kind) => `on this ${kind}`,
	above: (kind) => `on a namespace above this ${kind}`,
	source: () => 'on or above a table whose files this one reads',
};
/** After a lock: where it lies, seen from the object. */
export const liesWhere = ({ lies }: LockOnObject, kind: LabelScope): string =>
	`lies ${WHERE[lies](kind)}`;

/** One lock on an object, as a sentence. */
export const lockSays = (lock: LockOnObject, kind: LabelScope): string =>
	lock.name
		? `Lock ${lock.name} ${liesWhere(lock, kind)}.`
		: `A lock whose name you may not see ${liesWhere(lock, kind)}.`;

/** Who can let somebody in past the locks. */
export function whomToAsk(locks: readonly LockOnObject[]): string {
	const projects = new Set(locks.flatMap(({ project }) => project ?? []));
	if (projects.size === 0) return 'Ask whoever administers the lakehouse who can let you in.';
	const managers = [...projects].map((project) => `a lock manager of project ${project}`);
	const named = `Ask ${AND.format(managers)} to let you in`;
	return locks.every(({ project }) => project)
		? `${named}.`
		: `${named}, and whoever administers the lakehouse about the lock whose name you may not see.`;
}

/** Said after whom to ask, where the reader is not told whether the project waits. */
export const MAY_WAIT =
	'If you are let in already, the project may still be waiting for its locks, and until they are in place nobody reaches its rows.';

/** The same time of day, `days` from now. */
export function endAfter(days: number, now: Date = new Date()): string {
	const end = new Date(now);
	end.setDate(end.getDate() + days);
	return end.toISOString();
}

/** The last moment of a day that a date field names (`2027-02-01`), in the reader's time zone; `null` for what is no date,
 *  such as a year of five digits. */
export function endOfDay(day: string): string | null {
	const end = new Date(`${day}T23:59:59`);
	return Number.isNaN(end.getTime()) ? null : end.toISOString();
}

/** Today as a date field names it, in the reader's time zone. */
export function today(now: Date = new Date()): string {
	const two = (n: number): string => String(n).padStart(2, '0');
	return `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
}
