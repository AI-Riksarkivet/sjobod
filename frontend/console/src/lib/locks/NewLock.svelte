<script lang="ts">
	// Makes a lock. It lies nowhere at first, so it locks nothing yet.
	import * as Field from '@ui-kit/core/field';
	import { Input } from '@ui-kit/core/input';
	import { refusedInWords } from '#lib/people/refused.ts';
	import FormDialog from './FormDialog.svelte';
	import { defineLock } from './locks.api.ts';

	let {
		project,
		names,
		onclose,
	}: {
		project: string;
		/** The locks the project has. Making one of them again would only change its description. */
		names: readonly string[];
		onclose: () => void;
	} = $props();

	let name = $state('');
	let description = $state('');
	const wanted = $derived(name.trim());
	const taken = $derived(names.includes(wanted));

	async function send(): Promise<string | null> {
		const res = await defineLock({
			project,
			name: wanted,
			description: description.trim() || null,
		});
		return res.ok ? null : refusedInWords(res, `Making lock ${wanted}`);
	}
</script>

<FormDialog
	title="New lock"
	explanation="Where a lock lies, nobody reads or writes rows but those you let in. You choose where it lies and whom it lets in once it is made."
	action="Make lock"
	ready={wanted !== '' && !taken}
	{send}
	{onclose}
>
	<Field.Root label="Name" error={taken ? `This project has a lock ${wanted} already.` : null}>
		{#snippet children(control)}
			<Input {...control} bind:value={name} autocomplete="off" placeholder="patient-data" />
		{/snippet}
	</Field.Root>
	<Field.Root label="What it protects (optional)">
		{#snippet children(control)}
			<Input {...control} bind:value={description} autocomplete="off" />
		{/snippet}
	</Field.Root>
</FormDialog>
