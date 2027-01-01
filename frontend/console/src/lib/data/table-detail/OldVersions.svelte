<script lang="ts">
	// For how long a table's old versions are kept, with the controls to set, edit and remove a policy of its own, and the
	// removal of old versions now. A policy also sets when the due list names the table for a compaction or an index update,
	// which Sjöbod never makes itself.
	import { Trash2 } from '@lucide/svelte';
	import * as Alert from '@ui-kit/core/alert';
	import { Button } from '@ui-kit/core/button';
	import {
		ALWAYS_KEPT,
		governedBy,
		keptInWords,
		type EffectivePolicy,
		type Policy,
	} from '#lib/policies.ts';
	import ConfirmWrite from '#lib/ConfirmWrite.svelte';
	import { PolicyForm } from '#lib/policy-form.svelte.ts';
	import { MODIFIERS_ONLY } from '#lib/write-failed.ts';
	import { deleteTablePolicy, setTablePolicy } from '../remote/catalog.api';
	import PolicyBadges from '../PolicyBadges.svelte';
	import PolicyFields from '../PolicyFields.svelte';
	import RemoveVersions from './RemoveVersions.svelte';

	let {
		table,
		policy,
		effectivePolicy,
		policyUnavailable,
		onchanged,
	}: {
		table: string;
		/** The table's own policy. */
		policy: Policy | null;
		effectivePolicy: EffectivePolicy | null;
		policyUnavailable: boolean;
		onchanged: () => Promise<void>;
	} = $props();

	const form = new PolicyForm({
		set: (body) => setTablePolicy({ table, policy: body }),
		remove: () => deleteTablePolicy({ table }),
		settled: () => onchanged(),
		act: 'change this table’s policy',
		rule: MODIFIERS_ONLY,
	});
</script>

<div class="flex flex-col gap-7">
	<section class="flex flex-col gap-3" aria-labelledby="kept-for">
		<h3 id="kept-for" class="text-sm">For how long they are kept</h3>
		{#if form.editing}
			<PolicyFields
				bind:draft={form.draft}
				busy={form.busy}
				onsave={form.save}
				oncancel={form.cancel}
			/>
		{:else if policyUnavailable}
			<Alert.Root variant="warning" size="sm">
				<Alert.Title>
					The policy could not be read right now, so it is not offered for editing: a save from an
					old read could overwrite it.
				</Alert.Title>
			</Alert.Root>
		{:else}
			{#if effectivePolicy}
				<p class="text-sm" data-testid="kept-for">
					{keptInWords(effectivePolicy)}
					{ALWAYS_KEPT}
				</p>
				<p class="text-muted-foreground text-sm">{governedBy(effectivePolicy)}</p>
			{/if}
			<div class="flex flex-wrap items-center gap-2">
				{#if policy}
					<PolicyBadges {policy} />
					<Button variant="secondary" size="sm" onclick={() => form.edit(policy)}>Edit</Button>
					<Button
						variant="destructive"
						size="sm"
						disabled={form.busy}
						onclick={() => (form.removing = policy)}
					>
						<Trash2 aria-hidden="true" /> Remove
					</Button>
				{:else}
					<Button variant="secondary" size="sm" onclick={() => form.edit(policy)}
						>Set a policy for this table</Button
					>
				{/if}
			</div>
		{/if}
		{#if form.error}
			<Alert.Root live="assertive" variant="destructive" size="sm"
				><Alert.Title>{form.error}</Alert.Title></Alert.Root
			>
		{/if}
	</section>

	<RemoveVersions {table} {onchanged} />
</div>

<ConfirmWrite
	bind:about={form.removing}
	title={() => 'Remove this table’s maintenance policy?'}
	actionLabel={() => 'Remove'}
	busy={form.busy}
	onconfirm={form.remove}
>
	The nearest namespace that has a policy then governs the table, else the project’s, else the
	estate’s defaults. They can delete old versions that this policy keeps.
</ConfirmWrite>
