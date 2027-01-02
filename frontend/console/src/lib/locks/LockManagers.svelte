<script lang="ts">
	// Who places and lifts a project's locks and lets people in. Only an estate admin appoints and removes them.
	import { UserPlus } from '@lucide/svelte';
	import * as Alert from '@ui-kit/core/alert';
	import { Button } from '@ui-kit/core/button';
	import * as Field from '@ui-kit/core/field';
	import { Spinner } from '@ui-kit/core/spinner';
	import { principalKey } from '#lib/access/principal.ts';
	import ConfirmWrite from '#lib/ConfirmWrite.svelte';
	import NothingHere from '#lib/NothingHere.svelte';
	import PrincipalField from '#lib/people/PrincipalField.svelte';
	import { refusedInWords } from '#lib/people/refused.ts';
	import ReadFailed from '#lib/ReadFailed.svelte';
	import { principalLabel } from '#lib/remote/principal-names.svelte.ts';
	import FormDialog from './FormDialog.svelte';
	import HolderRow from './HolderRow.svelte';
	import { appointLockManager, fetchLockManagers, removeLockManager } from './locks.api.ts';

	let {
		project,
		appoints,
		appointing = $bindable(),
		first,
	}: {
		project: string;
		/** Whether the reader may appoint and remove them. */
		appoints: boolean;
		/** Whether the dialog that appoints one is open. */
		appointing: boolean;
		/** Whether the button for it stands here, and not in the page's head. */
		first: boolean;
	} = $props();

	const read = $derived(fetchLockManagers(project));
	const answer = $derived(read.current);
	const called = (principal: string): string => principalLabel(principal).text;

	let who = $state('');
	const key = $derived(principalKey(who.trim()));
	async function appoint(): Promise<string | null> {
		const res = await appointLockManager({ project, principal: key });
		return res.ok ? null : refusedInWords(res, `Appointing ${called(key)}`);
	}
	function close(): void {
		appointing = false;
		who = '';
	}

	let leaving = $state<string | null>(null);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	async function remove(principal: string): Promise<void> {
		if (busy) return;
		busy = true;
		problem = null;
		try {
			const res = await removeLockManager({ project, principal });
			if (!res.ok) problem = refusedInWords(res, `Removing ${called(principal)}`);
		} finally {
			busy = false;
		}
	}
</script>

<section class="flex flex-col gap-2 border-t pt-5" aria-labelledby="lock-managers">
	<div class="flex min-h-7 items-center gap-2">
		<h2 id="lock-managers" class="m-0 text-base">Lock managers</h2>
		{#if appoints && first}
			<Button variant="secondary" size="sm" class="ml-auto" onclick={() => (appointing = true)}
				><UserPlus aria-hidden="true" /> Appoint a lock manager</Button
			>
		{/if}
	</div>
	<p class="text-muted-foreground m-0 max-w-[78ch] text-sm">
		They alone place and lift the locks here and decide who is let in. The project's admins do not,
		unless they are appointed too. An estate admin appoints them.
	</p>
	{#if answer === undefined}
		<Spinner label="Reading the lock managers…" showLabel />
	{:else if !answer.ok}
		<ReadFailed
			what="The lock managers"
			failure={answer}
			onretry={() => void read.refresh().catch(() => undefined)}
		/>
	{:else if answer.data.length === 0}
		<NothingHere
			>Nobody. Until one is appointed, no lock here can be made, placed or lifted.</NothingHere
		>
	{:else}
		<ul class="m-0 flex max-w-xl list-none flex-col gap-1 p-0" aria-label="Lock managers">
			{#each answer.data as holder (holder.principal)}
				<HolderRow {holder}>
					{#snippet actions()}
						{#if appoints && holder.managed_by !== 'git' && holder.state !== 'removing'}
							<Button
								variant="ghost"
								size="xs"
								class="text-muted-foreground hover:text-destructive"
								aria-label="Remove lock manager {called(holder.principal)}"
								onclick={() => (leaving = holder.principal)}>Remove</Button
							>
						{/if}
					{/snippet}
				</HolderRow>
			{/each}
		</ul>
	{/if}
	{#if problem}
		<Alert.Root live="assertive" variant="destructive" size="sm"
			><Alert.Title>{problem}</Alert.Title></Alert.Root
		>
	{/if}
</section>

{#if appointing}
	<FormDialog
		title="Appoint a lock manager"
		explanation="They place and lift the locks of project {project} and decide who is let in, themselves included."
		action="Appoint"
		ready={key !== ''}
		send={appoint}
		onclose={close}
	>
		<Field.Root label="Who" description="A person or a machine account, never a role.">
			{#snippet children({ id })}
				<PrincipalField {id} bind:value={who} label="Who" {project} roles={false} searchable />
			{/snippet}
		</Field.Root>
	</FormDialog>
{/if}

<ConfirmWrite
	bind:about={leaving}
	title={(principal) => `Remove lock manager ${called(principal)}?`}
	actionLabel={() => 'Remove'}
	{busy}
	onconfirm={remove}
>
	They can no longer change a lock here. The locks stay, and so does everybody they let in.
</ConfirmWrite>
