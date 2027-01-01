/** What a permit allows, in words, and what the catalog says where it gives none. */
import type { ApiFailure } from '#lib/api/client.ts';
import { DELIMITER } from '#lib/api/identifiers.ts';
import { capitalised } from '#lib/capitalised.ts';
import { catalogPath } from '#lib/catalog-trail.ts';
import { plural } from '#lib/plural.ts';
import { asSentence, type Piece } from '#lib/sentence.ts';
import { writeFailed } from '#lib/write-failed.ts';
import type { NewPermit, Permit, Rung } from './permits.api.ts';

/** What the account may do with a table or a namespace, to choose from. */
export const RUNG_LABELS: Readonly<Record<Rung, string>> = {
	describer: 'See it, not its rows',
	reader: 'Read its rows',
	writer: 'Read, add and replace rows',
};

type Covered = { kind: 'table' | 'namespace'; name: string; rung: Rung };

function allowed({ kind, name, rung }: Covered): Piece[] {
	const it = { words: catalogPath(name), title: name };
	const verb = { describer: 'see', reader: 'read', writer: 'read and write' }[rung];
	const all = rung === 'describer' ? 'what is in' : 'everything in';
	return [
		`${verb} ${kind === 'namespace' ? `${all} ` : ''}`,
		it,
		rung === 'describer' ? ' (not the rows)' : '',
	];
}

/** `read and write acme › raw › orders, and read everything in acme › raw`. */
export const allowedInWords = (covered: readonly Covered[], hidden = 0): Piece[] => {
	const parts = [
		...covered.map(allowed),
		...(hidden > 0 ? [[`reach ${plural(hidden, 'object')} in projects you do not manage`]] : []),
	];
	return parts.flatMap((part, i) => {
		if (i === 0) return part;
		return [i === parts.length - 1 ? ', and ' : ', ', ...part];
	});
};

/** How a permit ended before its time. `yours` is for the person who gave it. */
export function endedInWords({ ended, ends_at }: Permit, yours: boolean, me: string): Piece[] {
	if (!ended) return ['Ran out ', { at: ends_at }, '.'];
	const at = { at: ended.at };
	if (ended.by === me) return ['You ended it ', at, '.'];
	switch (ended.how) {
		case 'person':
			return ['Ended by the person who gave it ', at, '.'];
		case 'administrator':
			return ['Ended by an administrator ', at, '.'];
		case 'offboarding':
			return [
				`Ended when ${yours ? 'you or the account' : 'one of them'} was offboarded `,
				at,
				'.',
			];
	}
}

/** What a name that a person picked or pasted stands for: `table:acme$raw$orders`, or the name alone. */
export function pickedObject(value: string): { kind: 'table' | 'namespace'; id: string } | null {
	const [, kind, id] = /^(table|namespace):(.+)$/.exec(value) ?? [];
	if (id !== undefined) return { kind: kind === 'table' ? 'table' : 'namespace', id };
	const name = value.trim();
	if (name === '') return null;
	// With nothing else to go by, two parts are a namespace and more are a table.
	return { kind: name.split(DELIMITER).length > 2 ? 'table' : 'namespace', id: name };
}

/** Where on the form the catalog's reason belongs: a field, one of the objects by its place, or the form as a whole. */
export type Problem = { at: 'account' | 'end' | 'form' | number; words: string };

export function notGiven(failure: ApiFailure, { objects }: Pick<NewPermit, 'objects'>): Problem {
	const detail = failure.detail.replace('permits standing', 'active permits');
	const words = writeFailed(
		{ ...failure, detail },
		{
			act: 'give this permit',
			maybe: 'the permit may have been given',
			rule: detail,
			repeatable: true,
		},
	);
	const { permit_field: field, permit_object: at, permit_refusal: refusal } = failure.members ?? {};
	const reason = asSentence(capitalised(detail));
	if (field === 'ends_at')
		return {
			at: 'end',
			words:
				refusal === 'ends_in_the_past'
					? 'This is in the past. Choose a later end.'
					: 'A permit lasts at most 24 hours. Choose an earlier end.',
		};
	if (field === 'account')
		return {
			at: 'account',
			words:
				refusal === 'not_a_machine_account'
					? 'This is not the key of a machine account. Ask whoever runs the agent for it.'
					: reason,
		};
	const named = typeof at === 'number' ? objects[at] : undefined;
	if (field !== 'objects' || typeof at !== 'number' || named === undefined)
		return { at: 'form', words };
	if (refusal === 'named_twice')
		return { at, words: 'This is named twice. A permit says one thing about each object.' };
	if (refusal !== 'not_held') return { at, words: reason };
	return {
		at,
		words:
			failure.status === 404
				? `There is no ${named.kind} ${catalogPath(named.id)} that you can see.`
				: 'You may not do this here yourself, so you cannot let an account do it.',
	};
}
