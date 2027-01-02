// How a lock's places and the people it names are said.
import { leafSegment } from '#lib/api/identifiers.ts';
import { catalogPath } from '#lib/catalog-trail.ts';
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
	if (state === 'locking') return [...about, warning('Being locked')];
	if (state === 'unlocking') return [...about, warning('Being lifted, and locked until then')];
	return about;
}

const DAY_MS = 86_400_000;
const SOON_MS = 3 * DAY_MS;

/** What needs to be noticed of somebody a lock names. */
export function holderSays({ state, ends_at }: LockHolder, now: number = Date.now()): Said | null {
	if (state === 'adding') return warning('Being let in');
	if (state === 'removing') return warning('Being removed');
	if (!ends_at) return null;
	const left = Date.parse(ends_at) - now;
	if (left <= 0) return quiet('Ended');
	return left < SOON_MS ? warning('Ends soon') : null;
}

/** Whether the catalog is still finishing a change of it. */
export const unsettled = ({ places, cleared, upkeep }: Lock): boolean =>
	places.some(({ state }) => state !== 'locked') ||
	[...cleared, ...upkeep].some(({ state }) => state !== 'held');

/** Why a lock that the project expects does not stand. `lock` is `undefined` where the reader may not read it. */
export function missingBecause(defined: boolean, lock: Lock | undefined): string {
	if (!defined) return 'It is not made yet.';
	if (lock === undefined) return 'It does not lie yet everywhere it has to.';
	if (lock.places.length === 0) return 'It lies nowhere yet.';
	if (lock.places.every(({ state }) => state !== 'locked')) return 'It is being placed.';
	return 'It does not lie yet on every namespace that git names for it.';
}

/** The same time of day, `days` from now. */
export function endAfter(days: number, now: Date = new Date()): string {
	const end = new Date(now);
	end.setDate(end.getDate() + days);
	return end.toISOString();
}

/** The last moment of a day that a date field names (`2027-02-01`), in the reader's time zone. */
export const endOfDay = (day: string): string => new Date(`${day}T23:59:59`).toISOString();
