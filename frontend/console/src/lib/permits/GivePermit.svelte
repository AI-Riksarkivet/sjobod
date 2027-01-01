<script lang="ts">
	// The button that gives a machine account a permit, and the dialog behind it, which afterwards says what the account's
	// program has to send.
	import { KeyRound, Plus, X } from '@lucide/svelte';
	import * as Alert from '@ui-kit/core/alert';
	import { Button, buttonVariants } from '@ui-kit/core/button';
	import { Dialog } from '@ui-kit/core/dialog';
	import * as Field from '@ui-kit/core/field';
	import { Select } from '@ui-kit/core/select';
	import ObjectField from '#lib/access/ObjectField.svelte';
	import { principalKey } from '#lib/access/principal.ts';
	import { capitalised } from '#lib/capitalised.ts';
	import { catalogPath } from '#lib/catalog-trail.ts';
	import { WriteKey } from '#lib/data/write-key.svelte.ts';
	import PickField from '#lib/PickField.svelte';
	import { plural } from '#lib/plural.ts';
	import { principalLabel } from '#lib/remote/principal-names.svelte.ts';
	import type { Piece } from '#lib/sentence.ts';
	import Sentence from '#lib/Sentence.svelte';
	import { unlessBusy } from '#lib/unless-busy.ts';
	import {
		LONGEST_HOURS,
		makePermit,
		MOST_OBJECTS,
		RUNGS,
		type Permit,
		type Rung,
	} from './permits.api.ts';
	import PermitHeader from './PermitHeader.svelte';
	import { allowedInWords, notGiven, pickedObject, RUNG_LABELS, type Problem } from './words.ts';

	let {
		accounts,
	}: {
		/** The accounts the reader gave a permit before, to pick from. */
		accounts: readonly string[];
	} = $props();

	type Row = { key: number; picked: string; rung: string };
	const emptyRow = (key: number): Row => ({ key, picked: '', rung: 'reader' });

	/** In hours. The last is a little short of a day, so that a clock that runs fast does not ask for more than one. */
	const LASTING = [1, 4, 8, LONGEST_HOURS];
	const SHORT_OF_A_DAY_MS = 2 * 60_000;
	const endAfter = (hours: number): string =>
		new Date(
			Date.now() + hours * 3_600_000 - (hours === LONGEST_HOURS ? SHORT_OF_A_DAY_MS : 0),
		).toISOString();

	let open = $state(false);
	let account = $state('');
	let typed = $state('');
	let rows = $state<Row[]>([emptyRow(0)]);
	let hours = $state('1');
	let busy = $state(false);
	let problem = $state.raw<Problem | null>(null);
	let given = $state.raw<Permit | null>(null);

	const key = new WriteKey();
	/** What was asked for under the key held. Its end stays the same when it is sent again. */
	let asked: { form: string; ends_at: string } | null = null;

	const who = $derived(principalKey(account.trim()));
	const name = $derived(who === '' ? '' : principalLabel(who).text);
	const known = $derived(
		accounts
			.map((value) => ({ value, label: principalLabel(value).text, code: value }))
			.filter(({ label, value }) =>
				`${label} ${value}`.toLowerCase().includes(typed.trim().toLowerCase()),
			),
	);
	const objects = $derived(
		rows.map(({ picked, rung }) => {
			const object = pickedObject(picked);
			return object && { ...object, rung: rung as Rung };
		}),
	);
	const wanted = $derived(objects.filter((object) => object !== null));
	const ready = $derived(who !== '' && wanted.length > 0 && wanted.length === rows.length);
	const form = $derived(JSON.stringify([who, wanted, hours]));

	const effect = $derived.by((): Piece[] | null =>
		ready
			? [
					{ words: name, title: who },
					' may ',
					...allowedInWords(wanted.map(({ id, ...rest }) => ({ ...rest, name: id }))),
					`, for ${plural(Number(hours), 'hour')}.`,
				]
			: null,
	);

	const problemAt = (at: Problem['at']): string | null =>
		problem?.at === at ? problem.words : null;
	const named = (picked: string): string => {
		const object = pickedObject(picked);
		return object ? `${capitalised(object.kind)} ${catalogPath(object.id)}` : '';
	};

	function add(): void {
		rows.push(emptyRow(Math.max(...rows.map((row) => row.key)) + 1));
	}
	function leaveOut(row: Row): void {
		rows = rows.filter((other) => other.key !== row.key);
		problem = null;
	}

	function reset(opened: boolean): void {
		if (!opened) return;
		account = '';
		typed = '';
		rows = [emptyRow(0)];
		hours = '1';
		problem = null;
		given = null;
	}

	async function give(): Promise<void> {
		if (busy || !ready) return;
		busy = true;
		problem = null;
		if (asked?.form !== form || !key.pending(form))
			asked = { form, ends_at: endAfter(Number(hours)) };
		const request = { account: who, objects: wanted, ends_at: asked.ends_at };
		try {
			const answer = await makePermit({ ...request, key: key.take(form) });
			key.settle(answer);
			if (answer.ok) given = answer.data;
			else problem = notGiven(answer, request);
		} finally {
			busy = false;
		}
	}
</script>

<Dialog.Root
	bind:open={
		() => open,
		unlessBusy(
			() => busy,
			(next) => (open = next),
		)
	}
	onOpenChange={reset}
>
	<Dialog.Trigger class={buttonVariants({ size: 'sm' })}>
		<KeyRound aria-hidden="true" /> Give a permit
	</Dialog.Trigger>
	<Dialog.Content class="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-xl">
		{#if given}
			<Dialog.Title>The permit is given</Dialog.Title>
			<PermitHeader permit={given} />
			<div class="flex justify-end">
				<Button onclick={() => (open = false)}>Done</Button>
			</div>
		{:else}
			<Dialog.Title>Give a permit</Dialog.Title>
			<Dialog.Description>
				An agent's machine account may then work for you, on what you name here and for a limited
				time. It never gets more than you have yourself, or more than the account was given.
			</Dialog.Description>
			<form
				class="flex flex-col gap-5"
				onsubmit={(event) => {
					event.preventDefault();
					void give();
				}}
			>
				<Field.Root
					label="Machine account"
					description="Ask whoever runs the agent for its account's key. It looks like dex-client~reporter."
					error={problemAt('account')}
				>
					{#snippet children(control)}
						<PickField
							{...control}
							bind:value={account}
							bind:typed
							label="Machine account"
							shown={name}
							groups={[{ heading: 'Accounts you gave a permit before', rows: known }]}
							noun={{ one: 'account', other: 'accounts' }}
							placeholder="Paste its key"
							searchPlaceholder="the account's key"
							empty="Paste the account's key."
						/>
					{/snippet}
				</Field.Root>
				<Field.Set class="gap-2">
					<Field.Legend class="text-foreground">Tables and namespaces it may reach</Field.Legend>
					{#each rows as row, i (row.key)}
						<Field.Root error={problemAt(i)}>
							{#snippet children(control)}
								<div class="flex items-center gap-2">
									<div class="min-w-0 flex-1">
										<ObjectField
											{...control}
											bind:value={row.picked}
											label="Table or namespace {i + 1}"
											shown={named(row.picked)}
											inWarehouse
										/>
									</div>
									<Select
										bind:value={row.rung}
										ariaLabel="What it may do with {i + 1}"
										options={RUNGS.map((value) => ({ value, label: RUNG_LABELS[value] }))}
									/>
									{#if rows.length > 1}
										<Button
											type="button"
											variant="ghost"
											size="icon-sm"
											aria-label="Leave out {named(row.picked) || `number ${i + 1}`}"
											disabled={busy}
											onclick={() => leaveOut(row)}><X aria-hidden="true" /></Button
										>
									{/if}
								</div>
							{/snippet}
						</Field.Root>
					{/each}
					{#if rows.length < MOST_OBJECTS}
						<Button
							type="button"
							variant="ghost"
							size="sm"
							class="self-start"
							disabled={busy}
							onclick={add}><Plus aria-hidden="true" /> Add another</Button
						>
					{/if}
				</Field.Set>
				<Field.Root label="It ends" error={problemAt('end')}>
					{#snippet children(control)}
						<Select
							{...control}
							bind:value={hours}
							ariaLabel="It ends"
							options={LASTING.map((n) => ({
								value: String(n),
								label: `After ${plural(n, 'hour')}`,
							}))}
						/>
					{/snippet}
				</Field.Root>
				{#if effect}
					<p class="m-0 text-sm [overflow-wrap:anywhere]" aria-live="polite">
						<Sentence pieces={effect} />
					</p>
				{/if}
				{#if problemAt('form')}
					<Alert.Root live="assertive" variant="destructive" size="sm">
						<Alert.Title>{problemAt('form')}</Alert.Title>
					</Alert.Root>
				{/if}
				<div class="flex justify-end gap-2">
					<Button type="button" variant="ghost" disabled={busy} onclick={() => (open = false)}>
						Cancel
					</Button>
					<Button type="submit" disabled={busy || !ready}>
						{busy ? 'Giving it…' : key.pending(form) ? 'Try again' : 'Give permit'}
					</Button>
				</div>
			</form>
		{/if}
	</Dialog.Content>
</Dialog.Root>
