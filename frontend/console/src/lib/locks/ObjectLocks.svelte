<script lang="ts">
	// The locks that a table or a namespace is under: where each lies, how the reader stands to them, and whom to ask. It
	// draws nothing where there is none.
	import { LockKeyhole } from '@lucide/svelte';
	import { Badge } from '@ui-kit/core/badge';
	import type { LabelScope } from '#lib/data/labels.ts';
	import { capitalised } from '#lib/capitalised.ts';
	import Link, { TEXT_LINK } from '#lib/Link.svelte';
	import { projectHref, type Scope } from '#lib/scope.ts';
	import { asSentence } from '#lib/sentence.ts';
	import { locksOver } from './object-locks.svelte.ts';
	import { changeSays, liesWhere, MAY_WAIT, whomToAsk } from './words.ts';

	let { kind, id, scope }: { kind: LabelScope; id: string; scope: Scope } = $props();

	const over = locksOver(() => ({ kind, id }));
	const ask = $derived(whomToAsk(over.locks));

	const REFUSED: Readonly<Record<LabelScope, string>> = {
		table: 'you can neither read nor change its rows',
		namespace: 'you can neither make tables here nor reach the rows of its tables',
	};
	const said = $derived.by((): string | null => {
		switch (over.standing) {
			case 'pending':
				return null;
			case 'waits':
				return over.onRecord || over.waitingSays === null
					? null
					: asSentence(capitalised(over.waitingSays));
			case 'let in':
				return 'You are let in.';
			case 'refused':
				return `A lock refuses you: ${REFUSED[kind]}. ${ask}${over.mayWait ? ` ${MAY_WAIT}` : ''}`;
			case 'no access':
			case 'unknown':
				return kind === 'table'
					? `Its rows need two things: access to the table, and being let in. ${ask}`
					: `Only who is let in reaches the rows of its tables. ${ask}`;
		}
	});
</script>

{#if over.unread}
	<p class="text-muted-foreground text-sm">Whether this {kind} is locked could not be read.</p>
{:else if over.locks.length > 0}
	<div class="flex flex-col gap-1 text-sm">
		<ul class="m-0 flex list-none flex-col gap-1 p-0" aria-label="Locks on this {kind}">
			{#each over.locks as lock, i (i)}
				{const change = $derived(changeSays(lock.state))}
				<li class="flex flex-wrap items-center gap-x-2">
					<LockKeyhole class="text-muted-foreground size-3.5 shrink-0" aria-hidden="true" />
					<span>
						{#if lock.name && lock.project}
							Lock
							<Link class={TEXT_LINK} href={projectHref(lock.project, 'locks')}>{lock.name}</Link
							>{`${lock.project === scope ? '' : ` of project ${lock.project}`} ${liesWhere(lock, kind)}.`}
						{:else}
							A lock {liesWhere(lock, kind)}. You may not see its name.
						{/if}
					</span>
					{#if change !== null}<Badge variant="warning">{change}</Badge>{/if}
				</li>
			{/each}
		</ul>
		{#if said !== null}
			<p class="text-muted-foreground max-w-[78ch]" data-testid="lock-standing">{said}</p>
		{/if}
	</div>
{/if}
