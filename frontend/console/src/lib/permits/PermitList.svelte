<script lang="ts">
	// The permits the reader gave, or those that reach into a project: the standing ones first, each with a way to end it.
	import type { Snippet } from 'svelte';
	import * as Alert from '@ui-kit/core/alert';
	import { Badge } from '@ui-kit/core/badge';
	import { Button } from '@ui-kit/core/button';
	import { CopyButton } from '@ui-kit/core/copy-button';
	import { Spinner } from '@ui-kit/core/spinner';
	import { page } from '$app/state';
	import type { ApiResult } from '#lib/api/client.ts';
	import ConfirmWrite from '#lib/ConfirmWrite.svelte';
	import { lastOf } from '#lib/last-of.svelte.ts';
	import NothingHere from '#lib/NothingHere.svelte';
	import { plural } from '#lib/plural.ts';
	import ReadFailed from '#lib/ReadFailed.svelte';
	import { principalLabel } from '#lib/remote/principal-names.svelte.ts';
	import type { Piece } from '#lib/sentence.ts';
	import Sentence from '#lib/Sentence.svelte';
	import { writeFailed } from '#lib/write-failed.ts';
	import { endPermit, fetchPermits, type Permit, type Permits } from './permits.api.ts';
	import { allowedInWords, endedInWords } from './words.ts';

	let {
		project = null,
		heading,
		none,
	}: {
		/** `null` for the reader's own. */
		project?: string | null;
		/** The level of the headings. */
		heading: 'h2' | 'h3';
		/** Said where no permit stands. */
		none: Snippet;
	} = $props();

	/** How many of those that no longer stand are shown at first, and with each press after that. */
	const STEP = 10;
	let shown = $state(STEP);
	let older = $state(0);

	const read = $derived(fetchPermits({ project, older }));
	// The list stays while a longer one is read.
	const held = lastOf<ApiResult<Permits>>(() => read.current ?? null);
	const answer = $derived(held());
	const me = $derived(page.data.me?.sub ?? '');

	const permits = $derived(answer?.ok ? answer.data.permits : []);
	const standing = $derived(permits.filter(({ state }) => state === 'standing'));
	const past = $derived(permits.filter(({ state }) => state !== 'standing'));
	const more = $derived(answer?.ok === true && (past.length > shown || answer.data.more));

	function showOlder(): void {
		shown += STEP;
		if (past.length < shown && answer?.ok && answer.data.more) older += 1;
	}

	// A permit runs out without anybody doing anything, so nothing announces it.
	$effect(() => {
		const next = Math.min(...standing.map(({ ends_at }) => Date.parse(ends_at)));
		if (next === Infinity) return;
		const timer = setTimeout(() => void read.refresh(), Math.max(next - Date.now(), 0) + 2000);
		return () => clearTimeout(timer);
	});

	const person = (key: string): Piece => {
		const { text, title } = principalLabel(key);
		return { words: text, title: title ?? key };
	};
	const sentence = (permit: Permit): Piece[] => [
		person(permit.account),
		...(project === null ? [] : [', for ', person(permit.person), ',']),
		permit.state === 'standing' ? ' may ' : ' could ',
		...allowedInWords(permit.objects, permit.objects_not_shown),
		...(permit.state === 'standing' ? [', until ', { at: permit.ends_at }] : []),
		'.',
	];

	let ending = $state.raw<Permit | null>(null);
	let busy = $state(false);
	let outcome = $state.raw<{ ok: boolean; words: string } | null>(null);

	async function end(permit: Permit): Promise<void> {
		if (busy) return;
		busy = true;
		outcome = null;
		const account = principalLabel(permit.account).text;
		try {
			const ended = await endPermit({ id: permit.id, account: permit.account });
			outcome = ended.ok
				? { ok: true, words: `${account} can no longer use this permit.` }
				: {
						ok: false,
						words: writeFailed(ended, {
							act: 'end this permit',
							maybe: 'it may have ended',
							rule: 'only who gave it and who administers a project in it may',
							repeatable: true,
						}),
					};
		} finally {
			busy = false;
		}
	}
</script>

{#snippet row(permit: Permit)}
	<li class="border-border/50 flex items-start gap-3 border-b py-2.5" data-testid="permit-row">
		<div class="flex min-w-0 flex-1 flex-col gap-1">
			<p class="m-0 [overflow-wrap:anywhere] [&_strong]:font-medium">
				<Sentence pieces={sentence(permit)} />
			</p>
			{#if permit.state === 'standing'}
				<p class="text-muted-foreground m-0 flex flex-wrap items-center gap-1 text-xs">
					Permit <span class="font-mono">{permit.id}</span>
					<CopyButton value={permit.id} label="permit id" />
				</p>
			{:else}
				<p class="text-muted-foreground m-0 text-xs">
					<Sentence pieces={endedInWords(permit, project === null, me)} />
				</p>
			{/if}
		</div>
		{#if permit.state === 'standing'}
			<Badge variant="success">Active</Badge>
			<Button
				variant="secondary"
				size="xs"
				disabled={busy}
				aria-label="End the permit of {principalLabel(permit.account).text}"
				onclick={() => {
					outcome = null;
					ending = permit;
				}}>End</Button
			>
		{:else}
			<Badge variant="secondary">{permit.state === 'ended' ? 'Ended' : 'Ran out'}</Badge>
		{/if}
	</li>
{/snippet}

<div class="flex flex-col gap-5 text-sm" data-testid="permits">
	{#if outcome}
		<Alert.Root
			live={outcome.ok ? 'polite' : 'assertive'}
			variant={outcome.ok ? 'success' : 'destructive'}
			size="sm"
		>
			<Alert.Title>{outcome.words}</Alert.Title>
		</Alert.Root>
	{/if}
	{#if answer === null}
		<Spinner label="Reading the permits…" showLabel />
	{:else if !answer.ok && answer.status === 406}
		<NothingHere>
			Authorization is off here, so everybody may do everything and there is nothing to permit.
		</NothingHere>
	{:else if !answer.ok}
		<ReadFailed what="The permits" failure={answer} onretry={() => void read.refresh()} />
	{:else}
		<section class="flex flex-col gap-1">
			<svelte:element this={heading} class={heading === 'h2' ? 'text-base' : 'text-sm'}
				>Active now</svelte:element
			>
			{#if standing.length === 0}
				<NothingHere>{@render none()}</NothingHere>
			{:else}
				<ul class="m-0 list-none p-0" aria-label="Active permits">
					{#each standing as permit (permit.id)}{@render row(permit)}{/each}
				</ul>
			{/if}
		</section>
		{#if past.length > 0 || answer.data.more}
			<section class="flex flex-col items-start gap-1">
				<svelte:element this={heading} class={heading === 'h2' ? 'text-base' : 'text-sm'}
					>Past permits</svelte:element
				>
				<ul class="m-0 w-full list-none p-0" aria-label="Past permits">
					{#each past.slice(0, shown) as permit (permit.id)}{@render row(permit)}{/each}
				</ul>
				{#if more}
					<Button variant="secondary" size="sm" disabled={read.loading} onclick={showOlder}
						>Show older</Button
					>
				{/if}
			</section>
		{/if}
	{/if}
</div>

<ConfirmWrite
	bind:about={ending}
	title={(permit) => `End the permit of ${principalLabel(permit.account).text}?`}
	actionLabel={() => 'End permit'}
	{busy}
	onconfirm={end}
>
	{#snippet children(permit)}
		{const account = $derived(principalLabel(permit.account).text)}
		{account} can then do nothing more under it, from its next request on. A storage credential it was
		given already works for at most 15 more minutes. What it wrote stays, and so does the access the account
		has of its own.
		{#if permit.objects_not_shown > 0}
			The whole permit ends, also for {plural(permit.objects_not_shown, 'object')} in other projects.
		{/if}
		{project === null ? 'You' : 'The person who gave it'} can give another at any time.
	{/snippet}
</ConfirmWrite>
