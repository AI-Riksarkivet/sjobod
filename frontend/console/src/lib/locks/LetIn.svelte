<script lang="ts">
	// Lets somebody in past a lock for a time, changes when their clearance ends, or names an account for its upkeep.
	import * as Field from '@ui-kit/core/field';
	import { Input } from '@ui-kit/core/input';
	import { Select } from '@ui-kit/core/select';
	import { principalKey } from '#lib/access/principal.ts';
	import Deadline from '#lib/data/Deadline.svelte';
	import PrincipalField from '#lib/people/PrincipalField.svelte';
	import { refusedInWords } from '#lib/people/refused.ts';
	import { plural } from '#lib/plural.ts';
	import { principalLabel } from '#lib/remote/principal-names.svelte.ts';
	import FormDialog from './FormDialog.svelte';
	import { letIn, type HolderRole } from './locks.api.ts';
	import { endAfter, endOfDay, today } from './words.ts';

	let {
		project,
		name,
		role,
		person = null,
		searchable,
		onclose,
	}: {
		project: string;
		/** The lock's. */
		name: string;
		role: HolderRole;
		/** Whose end is changed; `null` to let in somebody new. */
		person?: string | null;
		/** Whether the catalog answers the reader's searches for people. */
		searchable: boolean;
		onclose: () => void;
	} = $props();

	const LENGTHS = [1, 7, 30, 90];
	const NO_END = 'never';
	const A_DAY = 'day';

	let who = $state('');
	let length = $state('30');
	let day = $state('');

	const key = $derived(person ?? principalKey(who.trim()));
	const called = $derived(principalLabel(key).text);
	const ends = $derived.by((): string | null => {
		if (role === 'upkeep' || length === NO_END) return null;
		if (length === A_DAY) return endOfDay(day);
		return endAfter(Number(length));
	});
	// The catalog takes an end that has passed, because git can declare one.
	const badDay = $derived(
		role === 'cleared' && length === A_DAY && (ends === null || Date.parse(ends) <= Date.now()),
	);
	const ready = $derived(key !== '' && !badDay);

	const TEXTS = {
		cleared: {
			title: 'Let somebody in',
			explanation:
				'They can then reach what the lock protects, as far as they have been given access to it. Being let in gives no access of its own.',
			action: 'Let in',
		},
		upkeep: {
			title: 'Name an upkeep account',
			explanation:
				'A machine account that tidies the files of locked tables. It alone is given the files themselves, so name only one you trust.',
			action: 'Name it',
		},
	} as const;
	const texts = $derived(
		person === null
			? TEXTS[role]
			: {
					title: `When does ${called}’s clearance end?`,
					explanation: 'After that the lock refuses them, until somebody lets them in again.',
					action: 'Change the end',
				},
	);

	async function send(): Promise<string | null> {
		const res = await letIn({
			project,
			name,
			role,
			principal: key,
			...(ends === null ? {} : { ends_at: ends }),
		});
		if (res.ok) return null;
		return refusedInWords(
			res,
			person === null
				? role === 'cleared'
					? `Letting ${called} in`
					: `Naming ${called} for upkeep`
				: `Changing when ${called}’s clearance ends`,
		);
	}
</script>

<FormDialog {...texts} {ready} {send} {onclose}>
	{#if person === null}
		<Field.Root
			label={role === 'cleared' ? 'Who' : 'Machine account'}
			description={role === 'cleared'
				? 'A person or a machine account, not a role.'
				: 'Its key looks like dex-client~reporter.'}
		>
			{#snippet children({ id })}
				{#if role === 'cleared'}
					<PrincipalField {id} bind:value={who} label="Who" {project} roles={false} {searchable} />
				{:else}
					<PrincipalField {id} bind:value={who} label="Machine account" />
				{/if}
			{/snippet}
		</Field.Root>
	{/if}
	{#if role === 'cleared'}
		<Field.Root label="For how long">
			{#snippet children(control)}
				<Select
					{...control}
					bind:value={length}
					ariaLabel="For how long"
					options={[
						...LENGTHS.map((n) => ({ value: String(n), label: plural(n, 'day') })),
						{ value: A_DAY, label: 'Until a day you choose' },
						{ value: NO_END, label: 'With no end' },
					]}
				/>
			{/snippet}
		</Field.Root>
		{#if length === A_DAY}
			<Field.Root
				label="Last day"
				error={badDay && day !== '' ? 'Choose today or a later day.' : null}
			>
				{#snippet children(control)}
					<Input {...control} type="date" min={today()} max="9999-12-31" bind:value={day} />
				{/snippet}
			</Field.Root>
		{/if}
		{#if ends !== null && !badDay}
			<p class="text-muted-foreground m-0 text-sm">Ends <Deadline at={ends} />.</p>
		{/if}
	{/if}
</FormDialog>
