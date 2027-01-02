<script lang="ts">
	// One lock: where it lies and whom it lets in, with the controls of a lock manager. To anybody else it is a name and
	// what it protects. What git declares has no control.
	import { Ellipsis, LockKeyhole, Plus, UserPlus } from '@lucide/svelte';
	import * as Alert from '@ui-kit/core/alert';
	import { Button } from '@ui-kit/core/button';
	import { ConfirmByName } from '@ui-kit/core/confirm-by-name';
	import * as DropdownMenu from '@ui-kit/core/dropdown-menu';
	import { Spinner } from '@ui-kit/core/spinner';
	import { askAgain } from '#lib/ask-again.ts';
	import ConfirmWrite from '#lib/ConfirmWrite.svelte';
	import DeclaredInGit from '#lib/data/DeclaredInGit.svelte';
	import type { LabelDefinition } from '#lib/data/labels.ts';
	import { lastOf } from '#lib/last-of.svelte.ts';
	import NothingHere from '#lib/NothingHere.svelte';
	import OneFieldDialog from '#lib/OneFieldDialog.svelte';
	import { refusedInWords } from '#lib/people/refused.ts';
	import ReadFailed from '#lib/ReadFailed.svelte';
	import { principalLabel } from '#lib/remote/principal-names.svelte.ts';
	import HolderRow from './HolderRow.svelte';
	import LetIn from './LetIn.svelte';
	import {
		defineLock,
		deleteLock,
		fetchLock,
		letGo,
		liftLock,
		type HolderRole,
		type LockHolder,
		type LockPlace,
	} from './locks.api.ts';
	import PlaceLock from './PlaceLock.svelte';
	import PlaceRow from './PlaceRow.svelte';
	import { LOCK_IN_GIT_REASON, placeName, placePath, unsettled } from './words.ts';

	let {
		project,
		definition,
		manages,
		searchable,
	}: {
		project: string;
		definition: LabelDefinition;
		/** Whether the reader is a lock manager of the project. */
		manages: boolean;
		/** Whether the catalog answers the reader's searches for people. */
		searchable: boolean;
	} = $props();

	const uid = $props.id();
	const name = $derived(definition.name);
	const git = $derived(definition.managed_by === 'git');
	const read = $derived(manages ? fetchLock({ project, name }) : null);
	const answer = $derived(read?.current);
	const lock = $derived(answer?.ok ? answer.data : null);

	// The catalog finishes within a minute what a request left, and nothing tells the console when.
	const finishing = $derived(lock !== null && unsettled(lock));
	$effect(() => {
		if (finishing) return askAgain(() => void read?.refresh().catch(() => undefined));
	});

	const called = (principal: string): string => principalLabel(principal).text;

	type Asked =
		| { what: 'place' | 'describe' | 'rename' }
		| { what: 'let in'; role: HolderRole; person: string | null };
	/** The dialog that is open. */
	let asked = $state.raw<Asked | null>(null);
	const close = (): void => void (asked = null);

	let busy = $state(false);
	let message = $state.raw<{ ok: boolean; text: string } | null>(null);

	/** What is to be typed for: a place to lift the lock from, or the lock itself, to delete it. */
	let ending = $state.raw<LockPlace | 'lock' | null>(null);
	const held = lastOf(() => ending);
	const shown = $derived(held());
	let endError = $state<string | null>(null);
	function askEnd(what: LockPlace | 'lock'): void {
		ending = what;
		endError = null;
		message = null;
	}
	async function end(): Promise<void> {
		if (busy || ending === null) return;
		const what = ending;
		busy = true;
		endError = null;
		try {
			const res =
				what === 'lock'
					? await deleteLock({ project, name })
					: await liftLock({
							project,
							name,
							kind: what.kind,
							id: what.id,
							trashed: what.trashed,
						});
			if (res.ok) ending = null;
			else
				endError = refusedInWords(
					res,
					what === 'lock' ? `Deleting lock ${name}` : `Lifting the lock from ${placePath(what)}`,
				);
		} finally {
			busy = false;
		}
	}

	/** Whose leaving is asked about. */
	let leaving = $state.raw<{ role: HolderRole; holder: LockHolder } | null>(null);
	async function take({ role, holder }: NonNullable<typeof leaving>): Promise<void> {
		if (busy) return;
		busy = true;
		message = null;
		const who = called(holder.principal);
		try {
			const res = await letGo({ project, name, role, principal: holder.principal });
			message = res.ok
				? { ok: true, text: `${who} is no longer ${role === 'cleared' ? 'let in' : 'named'}.` }
				: { ok: false, text: refusedInWords(res, `Taking ${who} off lock ${name}`) };
		} finally {
			busy = false;
		}
	}

	async function change(to: {
		name?: string;
		description?: string | null;
	}): Promise<string | null> {
		const res = await defineLock({
			project,
			name: to.name ?? name,
			description: to.description === undefined ? (definition.description ?? null) : to.description,
			...(to.name === undefined ? {} : { renamed_from: name }),
		});
		return res.ok ? null : refusedInWords(res, `Changing lock ${name}`);
	}
</script>

{#snippet holders(role: HolderRole, of: readonly LockHolder[], label: string)}
	<ul class="m-0 flex list-none flex-col gap-1 p-0" aria-label={label}>
		{#each of as holder (holder.principal)}
			{const who = $derived(called(holder.principal))}
			<HolderRow {holder} ends={role === 'cleared'}>
				{#snippet actions()}
					{#if holder.managed_by !== 'git' && holder.state !== 'removing'}
						{#if role === 'cleared'}
							<Button
								variant="ghost"
								size="xs"
								class="text-muted-foreground"
								aria-label="Change when {who}’s clearance ends"
								onclick={() => (asked = { what: 'let in', role, person: holder.principal })}
								>Change end</Button
							>
						{/if}
						<Button
							variant="ghost"
							size="xs"
							class="text-muted-foreground hover:text-destructive"
							aria-label={role === 'cleared'
								? `Take ${who}’s clearance away`
								: `Name ${who} for upkeep no longer`}
							onclick={() => (leaving = { role, holder })}>Take away</Button
						>
					{/if}
				{/snippet}
			</HolderRow>
		{/each}
	</ul>
{/snippet}

<section class="rounded-lg border" aria-labelledby="{uid}-name">
	<header class="flex min-h-12 items-center gap-2 px-4 py-2">
		<LockKeyhole class="text-muted-foreground size-4 shrink-0" aria-hidden="true" />
		<h2 id="{uid}-name" aria-label="Lock {name}" class="m-0 text-base [overflow-wrap:anywhere]">
			{name}
		</h2>
		{#if definition.description}
			<span class="text-muted-foreground min-w-0 text-sm [overflow-wrap:anywhere]"
				>{definition.description}</span
			>
		{/if}
		<span class="ml-auto flex shrink-0 items-center gap-2">
			{#if git}<DeclaredInGit reason={LOCK_IN_GIT_REASON} />{/if}
			{#if lock}
				<DropdownMenu.Root>
					<DropdownMenu.Trigger>
						{#snippet child({ props })}
							<Button {...props} variant="ghost" size="icon-sm" aria-label="More for {name}"
								><Ellipsis aria-hidden="true" /></Button
							>
						{/snippet}
					</DropdownMenu.Trigger>
					<DropdownMenu.Content align="end" class="min-w-56">
						<DropdownMenu.Item
							onSelect={() => (asked = { what: 'let in', role: 'upkeep', person: null })}
							>Name an upkeep account…</DropdownMenu.Item
						>
						{#if !git}
							<DropdownMenu.Item onSelect={() => (asked = { what: 'describe' })}
								>Change what it protects…</DropdownMenu.Item
							>
							<DropdownMenu.Item onSelect={() => (asked = { what: 'rename' })}
								>Rename…</DropdownMenu.Item
							>
							<DropdownMenu.Separator />
							<DropdownMenu.Item class="text-destructive-ink" onSelect={() => askEnd('lock')}
								>Delete lock…</DropdownMenu.Item
							>
						{/if}
					</DropdownMenu.Content>
				</DropdownMenu.Root>
			{/if}
		</span>
	</header>

	{#if manages}
		<div class="border-t px-4 py-3">
			{#if answer === undefined}
				<Spinner label="Reading where it lies…" showLabel />
			{:else if !answer.ok}
				<ReadFailed
					what="Lock {name}"
					failure={answer}
					onretry={() => void read?.refresh().catch(() => undefined)}
				/>
			{:else}
				{const { places, cleared, upkeep } = $derived(answer.data)}
				<div class="grid grid-cols-2 gap-x-10">
					<div class="flex min-w-0 flex-col gap-2">
						<div class="flex min-h-7 items-center gap-2">
							<h3 class="m-0 text-sm">Where it lies</h3>
							<Button
								variant="secondary"
								size="sm"
								class="ml-auto"
								aria-label="Lock a place with {name}"
								onclick={() => (asked = { what: 'place' })}
								><Plus aria-hidden="true" /> Lock a place</Button
							>
						</div>
						{#if places.length === 0}
							<NothingHere>It lies nowhere, so it locks nothing yet.</NothingHere>
						{:else}
							<ul class="m-0 flex list-none flex-col gap-1 p-0" aria-label="Locked by {name}">
								{#each places as place (`${place.kind} ${place.id} ${place.trashed} ${place.changed_at}`)}
									<PlaceRow {place} scope={project}>
										{#snippet actions()}
											{#if place.managed_by !== 'git' && place.state !== 'unlocking'}
												<Button
													variant="ghost"
													size="xs"
													class="text-muted-foreground hover:text-destructive"
													aria-label="Lift {name} from {placePath(place)}"
													onclick={() => askEnd(place)}>Lift</Button
												>
											{/if}
										{/snippet}
									</PlaceRow>
								{/each}
							</ul>
						{/if}
					</div>
					<div class="flex min-w-0 flex-col gap-2">
						<div class="flex min-h-7 items-center gap-2">
							<h3 class="m-0 text-sm">Who is let in</h3>
							<Button
								variant="secondary"
								size="sm"
								class="ml-auto"
								aria-label="Let somebody in past {name}"
								onclick={() => (asked = { what: 'let in', role: 'cleared', person: null })}
								><UserPlus aria-hidden="true" /> Let somebody in</Button
							>
						</div>
						{#if cleared.length === 0}
							<NothingHere>Nobody. It refuses everybody, whatever access they have.</NothingHere>
						{:else}
							{@render holders('cleared', cleared, `Let in by ${name}`)}
						{/if}
						{#if upkeep.length > 0}
							<h3 class="m-0 mt-2 text-sm">
								Upkeep accounts <span class="text-muted-foreground font-normal"
									>tidy the files, and are given them</span
								>
							</h3>
							{@render holders('upkeep', upkeep, `Upkeep accounts of ${name}`)}
						{/if}
					</div>
				</div>
			{/if}
			{#if message}
				<Alert.Root
					class="mt-3"
					live={message.ok ? 'polite' : 'assertive'}
					variant={message.ok ? 'success' : 'destructive'}
					size="sm"
				>
					<Alert.Title>{message.text}</Alert.Title>
				</Alert.Root>
			{/if}
		</div>
	{/if}
</section>

{#if asked?.what === 'place' && lock}
	<PlaceLock {project} {lock} onclose={close} />
{:else if asked?.what === 'let in'}
	<LetIn {project} {name} role={asked.role} person={asked.person} {searchable} onclose={close} />
{:else if asked?.what === 'describe'}
	<OneFieldDialog
		title="What {name} protects"
		explanation="Every member of the project can read this."
		label="What it protects"
		initial={definition.description ?? ''}
		action="Save"
		save={(text) => change({ description: text || null })}
		onclose={close}
	/>
{:else if asked?.what === 'rename'}
	<OneFieldDialog
		title="Rename lock {name}"
		explanation="It stays where it lies, and lets in whom it lets in."
		label="New name"
		initial={name}
		required
		action="Rename lock"
		save={(to) => change({ name: to })}
		onclose={close}
	/>
{/if}

{#if shown !== null}
	<ConfirmByName
		bind:open={
			() => ending !== null,
			(open) => {
				if (!open) ending = null;
			}
		}
		title={shown === 'lock' ? `Delete lock ${name}` : `Lift lock ${name}`}
		name={shown === 'lock' ? name : placeName(shown)}
		actionLabel={shown === 'lock' ? 'Delete lock' : 'Lift the lock'}
		{busy}
		error={endError}
		onconfirm={end}
	>
		{#if shown === 'lock'}
			The lock goes for good, and with it who it lets in. Lift it from everywhere first.
		{:else if shown.kind === 'location'}
			These are the files of a table that is gone. Without the lock, whoever may register a table
			there can read them again.
		{:else if shown.trashed}
			Nobody reads a table in the trash. This lifts the lock from every dropped table that was
			called
			<strong>{placePath(shown)}</strong>. Once one is restored, everybody who has been given access
			to it can read and write its rows, unless another lock covers it.
		{:else}
			Everybody who has been given access to <strong>{placePath(
				shown,
			)}</strong> can read and write rows
			there again, unless another lock covers it.
		{/if}
	</ConfirmByName>
{/if}

<ConfirmWrite
	bind:about={leaving}
	title={({ role, holder }) =>
		role === 'cleared'
			? `Take ${called(holder.principal)}’s clearance away?`
			: `Name ${called(holder.principal)} for upkeep no longer?`}
	actionLabel={() => 'Take away'}
	{busy}
	onconfirm={take}
>
	{#snippet children({ role })}
		{#if role === 'cleared'}
			The lock refuses them from the next request on. What they were given access to stays as it is.
		{:else}
			It is given no more files. A credential it already has works until it runs out.
		{/if}
	{/snippet}
</ConfirmWrite>
