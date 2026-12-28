import * as v from 'valibot';
import type { ApiResult } from '#lib/api/client.ts';
import { CommitPageSchema, readCommit, type Commit } from '#lib/api/commit-feed.ts';
import { catalogJSON, parsed } from '#lib/doors.ts';
import { query } from '#lib/reads.svelte.ts';
import { askWhileBusy } from '#lib/while-busy.ts';

/**
 * The newest commits the caller may see, newest first. `window` is how many messages of the stream are read, so
 * the answer is shorter for a caller who may not see them all, and it names at most 50 tables
 * (`docs/COMMIT-EVENTS.md`).
 */
export async function readRecentCommits(
	window: number,
	sleep?: (ms: number) => Promise<void>,
): Promise<ApiResult<Commit[]>> {
	const page = parsed(
		await askWhileBusy(() => catalogJSON(`/management/v1/commit-events?limit=${window}`), sleep),
		CommitPageSchema,
	);
	return page.ok ? { ok: true, data: page.data.events.map(readCommit).toReversed() } : page;
}

/** {@link readRecentCommits} as a shared read. */
export const fetchRecentCommits = query(v.number(), (window: number) => readRecentCommits(window));
