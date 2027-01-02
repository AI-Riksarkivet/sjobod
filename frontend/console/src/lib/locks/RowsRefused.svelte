<script lang="ts">
	// In place of a table's rows that the catalog refused. Its answer names a project that waits for its locks, and never a
	// lock, which is said to be the reason only where the reader's rights tell it.
	import { LockKeyhole, ShieldAlert } from '@lucide/svelte';
	import * as Empty from '@ui-kit/core/empty';
	import { Spinner } from '@ui-kit/core/spinner';
	import { onMount } from 'svelte';
	import { capitalised } from '#lib/capitalised.ts';
	import { readRightsAgain } from '#lib/remote/my-permissions.svelte.ts';
	import { asSentence } from '#lib/sentence.ts';
	import { locksOver } from './object-locks.svelte.ts';
	import { lockSays, MAY_WAIT, whomToAsk } from './words.ts';

	let {
		table,
		refusal,
		narrowed = false,
	}: {
		table: string;
		/** What is said where no lock has a part in it. */
		refusal: string;
		/** Whether the rows were asked for with a choice, of columns or a version, which may be the reason by itself. */
		narrowed?: boolean;
	} = $props();

	const over = locksOver(() => ({ kind: 'table', id: table }), { always: true });
	// The reader may have been let in, or have had access, when the page was opened.
	onMount(() => readRightsAgain({ kind: 'table', id: table }));
	const ask = $derived(whomToAsk(over.locks));
	const lies = $derived(over.locks.map((lock) => lockSays(lock, 'table')).join(' '));

	type Said = { title: string; why: string[] };
	const said = $derived.by((): Said | null => {
		if (over.standing === 'waits')
			return {
				title: 'Nobody can read rows here yet',
				why: [
					over.waitingSays === null
						? 'The project waits for its locks.'
						: asSentence(capitalised(over.waitingSays)),
					'Once they are in place, whoever has access to the table and is let in can read its rows.',
				],
			};
		if (over.locks.length === 0 && over.standing === 'refused')
			return {
				title: 'Something other than access keeps these rows from you',
				why: [
					'You have access to this table. A lock, or a project that waits for its locks, keeps its rows from you. Whoever administers the lakehouse can tell which.',
				],
			};
		if (over.locks.length === 0 || (narrowed && over.standing !== 'refused')) return null;
		switch (over.standing) {
			case 'refused':
				return {
					title: 'A lock keeps these rows from you',
					why: [
						lies,
						`You have access to the table, and the lock asks for more. Being an owner of the table or an administrator does not help. ${ask}${over.mayWait ? ` ${MAY_WAIT}` : ''}`,
					],
				};
			case 'no access':
				return {
					title: 'You have no access to the rows of this table',
					why: [`It is also locked. ${lies}`, `Ask an owner of the table for access. ${ask}`],
				};
			default:
				return {
					title: 'The catalog refused you these rows',
					why: [
						`The table is locked. ${lies}`,
						`Either the lock or missing access may be the reason. Ask an owner of the table whether you have access. ${ask}`,
					],
				};
		}
	});
	const pending = $derived(!over.settled || over.standing === 'pending');
</script>

{#if pending}
	<Spinner label="Reading why…" showLabel />
{:else}
	<Empty.Root size="sm" align="start" layout="horizontal" data-testid="rows-refused">
		<Empty.Header class="max-w-[78ch]">
			<Empty.Media variant="icon"
				>{#if said === null}<ShieldAlert />{:else}<LockKeyhole />{/if}</Empty.Media
			>
			{#if said === null}
				<Empty.Description class="group-data-[size=sm]/empty:text-sm">{refusal}</Empty.Description>
			{:else}
				<Empty.Title>{said.title}</Empty.Title>
				{#each said.why as line (line)}
					<Empty.Description class="group-data-[size=sm]/empty:text-sm">{line}</Empty.Description>
				{/each}
			{/if}
		</Empty.Header>
	</Empty.Root>
{/if}
