import type { ApiFailure } from '#lib/api/client.ts';
import type { LabelScope } from '#lib/data/labels.ts';
import { fetchObjectLabels } from '#lib/data/remote/labels.api.ts';
import { readRightsAgain } from '#lib/remote/my-permissions.svelte.ts';
import { hearWrite } from './waiting.svelte.ts';

/** `rule`, by which a write of an object's rows was refused, with what a lock on it asks besides. The lock may be newer
 *  than the page, so a refusal has the locks and the reader's rights read again. */
export async function ruleUnderLocks(
	failure: ApiFailure,
	object: { kind: LabelScope; id: string },
	rule: string,
): Promise<string> {
	if (failure.status !== 403) return rule;
	hearWrite(object.id, failure);
	readRightsAgain(object);
	const read = fetchObjectLabels(object);
	await read.refresh().catch(() => undefined);
	const answer = read.current;
	return answer?.ok && (answer.data.locks ?? []).length > 0
		? `${rule}. The ${object.kind} is also locked, and a lock refuses owners and administrators too`
		: rule;
}
