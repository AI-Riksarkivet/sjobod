import type { ApiResult } from '#lib/api/client.ts';

/** Asks in all while the catalog answers 429. */
export const SEATED_ATTEMPTS = 3;
const LONGEST_WAIT_SECONDS = 5;

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** The answer to `ask`, which is called again after the wait that `Retry-After` names while a catalog replica that serves
 *  as many as it can answers 429. */
export async function askWhileBusy<T>(
	ask: () => Promise<ApiResult<T>>,
	sleep: (ms: number) => Promise<void> = pause,
): Promise<ApiResult<T>> {
	for (let attempt = 1; ; attempt += 1) {
		const answer = await ask();
		if (answer.ok || answer.status !== 429 || attempt >= SEATED_ATTEMPTS) return answer;
		await sleep(Math.min(answer.retryAfterSeconds ?? 1, LONGEST_WAIT_SECONDS) * 1000);
	}
}
