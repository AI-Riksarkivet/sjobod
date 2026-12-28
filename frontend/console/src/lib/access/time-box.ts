import type { components } from '#lib/api/generated/catalog.ts';
import { shortMoment } from '#lib/moment.ts';

// Reads a time-boxed grant's window from its condition, by the types the model gives the condition's
// parameters: the `duration` is how long it lasts, and the `timestamp` other than `current_time` is when it
// opened.

/** `{condition: {parameter: type}}`, as the model serves it. */
export type ModelConditions = Record<string, Record<string, string>>;

// Go takes a `u` and either Unicode mu for microseconds.
const UNIT_MS: Record<string, number> = {
	h: 3_600_000,
	m: 60_000,
	s: 1_000,
	ms: 1,
	us: 1e-3,
	'\u00b5s': 1e-3,
	'\u03bcs': 1e-3,
	ns: 1e-6,
};
const PART = `(\\d+(?:\\.\\d*)?|\\.\\d+)(${Object.keys(UNIT_MS)
	.sort((a, b) => b.length - a.length)
	.join('|')})`;
const DURATION = new RegExp(`^([+-]?)(0|(?:${PART})+)$`);

/** Milliseconds in a Go duration (`1h`, `90m`, `1h30m`, `1.5h`, `-1h`), or `null` for text that is not one. */
export function durationMs(text: string): number | null {
	const [, sign, parts = ''] = DURATION.exec(text) ?? [];
	if (sign === undefined) return null;
	const total = [...parts.matchAll(new RegExp(PART, 'g'))].reduce(
		(sum, [, amount, unit]) => sum + Number(amount) * (UNIT_MS[unit ?? ''] ?? 0),
		0,
	);
	return sign === '-' ? -total : total;
}

const parameterOf = (params: Record<string, string>, type: string): string | undefined =>
	Object.entries(params).find(([name, t]) => t === type && name !== 'current_time')?.[0];

type Condition = components['schemas']['TupleCondition'] | null | undefined;

/** How long a condition lets its grant last, and when that ends where the grant says when it began. */
function windowOf(
	condition: Condition,
	conditions: ModelConditions,
): { duration: string; endsAt: number | null } | null {
	if (!condition) return null;
	const params = conditions[condition.name];
	if (!params) return null;
	const spanParam = parameterOf(params, 'duration');
	const duration = spanParam === undefined ? undefined : condition.context?.[spanParam];
	if (typeof duration !== 'string') return null;
	const startParam = parameterOf(params, 'timestamp');
	const start = startParam === undefined ? undefined : condition.context?.[startParam];
	const opened = typeof start === 'string' ? Date.parse(start) : Number.NaN;
	const ms = durationMs(duration);
	return { duration, endsAt: Number.isNaN(opened) || ms === null ? null : opened + ms };
}

/** When a time-boxed grant ends, or `null` when it is permanent or does not say. */
export function endOf(condition: Condition, conditions: ModelConditions): string | null {
	const endsAt = windowOf(condition, conditions)?.endsAt ?? null;
	return endsAt === null ? null : new Date(endsAt).toISOString();
}

/** A condition's window in words ("for 1h, until 11 Nov, 21:30"), or `null` when the grant is
 *  permanent or its condition takes no duration. */
export function timeBoxLabel(condition: Condition, conditions: ModelConditions): string | null {
	const window = windowOf(condition, conditions);
	if (window === null) return null;
	const { duration, endsAt } = window;
	return endsAt === null ? `for ${duration}` : `for ${duration}, until ${shortMoment(endsAt)}`;
}
