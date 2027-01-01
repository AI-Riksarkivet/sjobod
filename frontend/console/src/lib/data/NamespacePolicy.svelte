<script lang="ts">
	// A namespace's maintenance policy, with the controls to set, edit and remove it. Key it by the namespace, or an
	// editor left open would save one namespace's draft to the next.
	//
	// A policy that could not be read ("unavailable") is not shown as "none", which would invite someone to overwrite it.
	import { Trash2 } from '@lucide/svelte';
	import { Button } from '@ui-kit/core/button';
	import * as Alert from '@ui-kit/core/alert';
	import PolicyBadges from './PolicyBadges.svelte';
	import { Spinner } from '@ui-kit/core/spinner';
	import { catalogPath } from '#lib/catalog-trail.ts';
	import { PolicyForm } from '#lib/policy-form.svelte.ts';
	import { MODIFIERS_ONLY } from '#lib/write-failed.ts';
	import ConfirmWrite from '#lib/ConfirmWrite.svelte';
	import NothingHere from '#lib/NothingHere.svelte';
	import { ALWAYS_KEPT } from '#lib/policies.ts';
	import {
		deleteNamespacePolicy,
		fetchNamespacePolicy,
		setNamespacePolicy,
	} from './remote/namespace.api';
	import PolicyFields from './PolicyFields.svelte';

	let {
		ns,
		read,
		changeable,
	}: {
		ns: string;
		read: ReturnType<typeof fetchNamespacePolicy>;
		/** Whether the reader may change the policy. */
		changeable: boolean;
	} = $props();

	const answer = $derived(read.current);
	const policy = $derived(answer?.ok ? answer.data : null);
	const part = $derived.by((): 'loading' | 'none' | 'set' | 'denied' | 'unavailable' => {
		if (read.error !== undefined) return 'unavailable';
		if (answer === undefined) return 'loading';
		if (answer.ok) return answer.data === null ? 'none' : 'set';
		if (answer.status === 401 || answer.status === 403) return 'denied';
		return 'unavailable';
	});
	const denied = $derived(
		answer?.ok === false && answer.status === 401
			? 'Sign in to view the maintenance policy.'
			: 'You may not see this policy: that needs read access to the namespace.',
	);

	const form = new PolicyForm({
		set: (body) => setNamespacePolicy({ namespace: ns, policy: body }),
		remove: () => deleteNamespacePolicy({ namespace: ns }),
		// The write itself started this read again.
		settled: () => fetchNamespacePolicy({ namespace: ns }),
		act: 'change this policy',
		rule: MODIFIERS_ONLY,
	});
</script>

<section class="mb-6 flex flex-col gap-1.5 text-sm">
	<div class="flex min-h-7 items-center gap-2">
		<h2 class="m-0 text-base">Maintenance policy</h2>
		{#if changeable && !form.editing && (part === 'none' || part === 'set')}
			<Button variant="secondary" size="sm" class="ml-auto" onclick={() => form.edit(policy)}
				>{part === 'none' ? 'Set policy' : 'Edit'}</Button
			>
			{#if policy}
				<Button
					variant="destructive"
					size="sm"
					disabled={form.busy}
					onclick={() => (form.removing = policy)}
				>
					<Trash2 size={12} /> Remove
				</Button>
			{/if}
		{/if}
	</div>
	{#if form.editing || policy}
		<p class="text-muted-foreground max-w-[78ch]">
			This policy governs every table in {catalogPath(ns)} that has none of its own and none on a namespace
			nearer to it. {ALWAYS_KEPT}
		</p>
	{/if}
	{#if form.editing}
		<PolicyFields
			bind:draft={form.draft}
			busy={form.busy}
			onsave={form.save}
			oncancel={form.cancel}
		/>
	{:else if part === 'loading'}
		<Spinner label="Loading policy…" showLabel />
	{:else if part === 'denied'}
		<Alert.Root variant="info" size="sm"><Alert.Title>{denied}</Alert.Title></Alert.Root>
	{:else if part === 'unavailable'}
		<Alert.Root variant="warning" size="sm">
			<Alert.Title>
				The policy could not be read right now, so it is not offered for editing: a save from an old
				read could overwrite it.
			</Alert.Title>
		</Alert.Root>
	{:else if policy}
		<div class="flex flex-wrap items-center gap-1.5"><PolicyBadges {policy} /></div>
	{:else}
		<NothingHere>
			No policy here. The nearest namespace above it that has one applies, then the project’s, then
			the estate’s defaults.
		</NothingHere>
	{/if}

	{#if form.error}
		<Alert.Root live="assertive" variant="destructive" size="sm"
			><Alert.Title>{form.error}</Alert.Title></Alert.Root
		>
	{/if}
</section>

<ConfirmWrite
	bind:about={form.removing}
	title={() => `Remove the maintenance policy of namespace ${catalogPath(ns)}?`}
	actionLabel={() => 'Remove'}
	busy={form.busy}
	onconfirm={form.remove}
>
	The nearest namespace above it that has a policy then governs its tables, else the project’s, else
	the estate’s defaults. They can delete old versions that this policy keeps.
</ConfirmWrite>
