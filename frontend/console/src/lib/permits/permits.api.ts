import * as v from 'valibot';
import { principalKey } from '#lib/access/principal.ts';
import type { ApiResult } from '#lib/api/client.ts';
import type { components } from '#lib/api/generated/catalog.ts';
import { mirrors } from '#lib/api/mirrors.ts';
import { catalogJSON, parsed } from '#lib/doors.ts';
import { command, query } from '#lib/reads.svelte.ts';
import { principalWords } from '#lib/remote/principal-names.svelte.ts';

// The permits people give machine accounts: a part of what the person may do, on named tables and namespaces, for a time.

type Wire = components['schemas'];

const KINDS = ['table', 'namespace'] as const;
export const RUNGS = ['describer', 'reader', 'writer'] as const;
export type Rung = (typeof RUNGS)[number];

/** The most tables and namespaces one permit covers. */
export const MOST_OBJECTS = 20;
/** The longest a permit lasts, in hours. */
export const LONGEST_HOURS = 24;

const PermitSchema = mirrors<Wire['PermitView']>()(
	v.object({
		id: v.string(),
		person: v.string(),
		account: v.string(),
		state: v.picklist(['standing', 'ended', 'expired']),
		made_at: v.string(),
		ends_at: v.string(),
		ended: v.optional(
			v.nullable(
				v.object({
					at: v.string(),
					how: v.picklist(['person', 'administrator', 'offboarding']),
					by: v.optional(v.nullable(v.string())),
				}),
			),
		),
		objects: v.array(
			v.object({
				kind: v.picklist(KINDS),
				uuid: v.string(),
				/** The name it had when the permit was made. */
				name: v.string(),
				rung: v.picklist(RUNGS),
			}),
		),
		/** How many more it covers, in projects the reader does not administer. */
		objects_not_shown: v.number(),
	}),
);
export type Permit = v.InferOutput<typeof PermitSchema>;

const PermitPageSchema = mirrors<Wire['PermitPage']>()(
	v.object({
		permits: v.array(PermitSchema),
		page_token: v.optional(v.nullable(v.string())),
	}),
);

const PAGE = 100;

export type Permits = {
	/** The latest made first. */
	permits: Permit[];
	/** Whether the catalog holds older ones. */
	more: boolean;
};

/**
 * The reader's own permits, or with `project` those that cover an object in it, which its administrators may read.
 *
 * The catalog lists the latest made first, and no permit lasts longer than {@link LONGEST_HOURS}, so reading on until one
 * made before that finds every standing one. `older` asks for that many pages more.
 */
export const fetchPermits = query(
	v.object({ project: v.nullable(v.string()), older: v.number() }),
	async ({ project, older }): Promise<ApiResult<Permits>> => {
		const since = Date.now() - LONGEST_HOURS * 3_600_000;
		const permits: Permit[] = [];
		let token: string | null = null;
		let left = older;
		for (;;) {
			const search = new URLSearchParams({ limit: String(PAGE) });
			if (project !== null) search.set('project', project);
			if (token !== null) search.set('page_token', token);
			const answer = parsed(
				// Each page names the next.
				// oxlint-disable-next-line no-await-in-loop
				await catalogJSON(`/management/v1/permits?${search}`),
				PermitPageSchema,
			);
			if (!answer.ok) return answer;
			permits.push(...answer.data.permits);
			token = answer.data.page_token ?? null;
			const last = permits.at(-1);
			const allStanding = last === undefined || Date.parse(last.made_at) < since;
			if (token === null || (allStanding && left-- <= 0))
				return { ok: true, data: { permits, more: token !== null } };
		}
	},
);

const NewPermit = v.object({
	account: v.pipe(v.string(), v.trim(), v.minLength(1)),
	objects: v.pipe(
		v.array(v.object({ kind: v.picklist(KINDS), id: v.string(), rung: v.picklist(RUNGS) })),
		v.minLength(1),
		v.maxLength(MOST_OBJECTS),
	),
	ends_at: v.string(),
	/** The catalog makes one permit however often this is sent with the same key. */
	key: v.string(),
});
export type NewPermit = v.InferOutput<typeof NewPermit>;

/** The reader must hold on each object the rung they give there. */
export const makePermit = command(
	({ account }: v.InferInput<typeof NewPermit>) => ({
		text: `Give ${principalWords(principalKey(account))} a permit`,
		principals: [principalKey(account)],
	}),
	NewPermit,
	async ({ key, ...permit }): Promise<ApiResult<Permit>> => {
		const result = parsed(
			await catalogJSON('/management/v1/permits', {
				method: 'POST',
				headers: { 'idempotency-key': key },
				body: JSON.stringify(permit satisfies Wire['PermitRequest']),
			}),
			PermitSchema,
		);
		fetchPermits.refreshEveryRead();
		return result;
	},
);

/** For the person who gave it, and whoever administers a project of an object in it. Ending one again changes nothing. */
export const endPermit = command(
	({ account }: { id: string; account: string }) => ({
		text: `End a permit of ${principalWords(account)}`,
		principals: [account],
	}),
	v.object({ id: v.string(), account: v.string() }),
	async ({ id }): Promise<ApiResult<Permit>> => {
		const result = parsed(
			await catalogJSON(`/management/v1/permits/${encodeURIComponent(id)}/end`, {
				method: 'POST',
			}),
			PermitSchema,
		);
		fetchPermits.refreshEveryRead();
		return result;
	},
);
