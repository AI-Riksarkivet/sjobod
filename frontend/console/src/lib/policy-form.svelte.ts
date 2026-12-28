import type { ApiResult } from './api/client.ts';
import { policyDraftOf, policyRequestFrom } from './policies.ts';
import type { Policy, PolicyDraft, PolicySetBody } from './policies.ts';
import { formInPanel } from './settings/open-forms.ts';
import { writeFailed } from './write-failed.ts';

/** What the form does with one object's policy. */
interface Writes {
	set: (policy: PolicySetBody) => Promise<ApiResult<unknown>>;
	remove: () => Promise<ApiResult<unknown>>;
	/** Waits until what the page shows is what the write made. */
	settled: () => Promise<unknown>;
	/** After "to": `change this policy`. */
	act: string;
	/** Who may do it: `only an admin of the project may`. */
	rule: string;
}

/** The form that sets, edits and removes a maintenance policy, and why its last write failed. Make it while a component
 *  starts. */
export class PolicyForm {
	editing = $state(false);
	busy = $state(false);
	error = $state<string | null>(null);
	draft = $state<PolicyDraft>(policyDraftOf(null));
	/** The policy whose removal is asked about. */
	removing = $state.raw<Policy | null>(null);
	#opened = $state.raw<PolicyDraft>(policyDraftOf(null));
	readonly #writes: Writes;

	constructor(writes: Writes) {
		this.#writes = writes;
		formInPanel({
			typed: () => this.editing && JSON.stringify(this.draft) !== JSON.stringify(this.#opened),
			busy: () => this.busy,
		});
	}

	/** Opens the form on the policy as it stands, or on an empty one. */
	edit(policy: Policy | null): void {
		this.#opened = policyDraftOf(policy);
		this.draft = policyDraftOf(policy);
		this.error = null;
		this.editing = true;
	}

	readonly cancel = (): void => {
		this.editing = false;
	};

	readonly save = (): Promise<void> =>
		this.#write(() => this.#writes.set(policyRequestFrom(this.draft, this.#opened)), this.cancel);

	readonly remove = (): Promise<void> => this.#write(() => this.#writes.remove());

	async #write(send: () => Promise<ApiResult<unknown>>, done?: () => void): Promise<void> {
		if (this.busy) return;
		this.busy = true;
		this.error = null;
		try {
			const answer = await send();
			if (answer.ok) {
				done?.();
				await this.#writes.settled();
			} else {
				const { act, rule } = this.#writes;
				this.error = writeFailed(answer, { act, rule, maybe: 'the policy may have changed' });
			}
		} finally {
			this.busy = false;
		}
	}
}
