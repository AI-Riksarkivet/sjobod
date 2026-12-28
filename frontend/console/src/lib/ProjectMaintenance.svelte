<script lang="ts">
	// A project's own maintenance policy, to set, edit or remove, and the table and namespace policies inside
	// the project that override it.
	//
	// A failed read never shows as "no policy": saving then would overwrite a stored policy nobody saw. The catalog
	// lists the policies only to whoever may set the project's, so the controls ask nothing more.
	import { Trash2 } from '@lucide/svelte';
	import Link from '#lib/Link.svelte';
	import { Button } from '@ui-kit/core/button';
	import * as Alert from '@ui-kit/core/alert';
	import * as Empty from '@ui-kit/core/empty';
	import * as Table from '@ui-kit/core/table';
	import { Spinner } from '@ui-kit/core/spinner';
	import { capitalised } from '#lib/capitalised.ts';
	import { catalogPath } from '#lib/catalog-trail.ts';
	import ConfirmWrite from '#lib/ConfirmWrite.svelte';
	import PolicyBadges from '#lib/data/PolicyBadges.svelte';
	import PolicyFields from '#lib/data/PolicyFields.svelte';
	import { PolicyForm } from '#lib/policy-form.svelte.ts';
	import { namespaceHref, tableHref } from '#lib/scope.ts';
	import { ALWAYS_KEPT } from '#lib/policies.ts';
	import {
		deleteProjectPolicy,
		fetchProjectPolicies,
		setProjectPolicy,
	} from '#lib/remote/policies.api.ts';
	import NothingHere from '#lib/NothingHere.svelte';

	let {
		project,
		read,
		declared,
	}: {
		project: string;
		read: ReturnType<typeof fetchProjectPolicies>;
		/** Git declares the project, so its admins may not set its policy. */
		declared: boolean;
	} = $props();

	const answer = $derived(read.current);
	const policies = $derived(answer?.ok ? answer.data : null);
	const part = $derived.by((): 'loading' | 'ok' | 'denied' | 'unavailable' => {
		if (answer === undefined) return read.error === undefined ? 'loading' : 'unavailable';
		if (answer.ok) return 'ok';
		if (answer.status === 401 || answer.status === 403) return 'denied';
		return 'unavailable';
	});
	const denied = $derived(
		answer?.ok === false && answer.status === 401
			? 'Sign in to view this project’s maintenance policies.'
			: 'Only an admin of this project may see its maintenance policies.',
	);

	const ownPolicy = $derived(
		policies?.policies.find((p) => p.kind === 'project' && p.id === project) ?? null,
	);
	const scopedPolicies = $derived((policies?.policies ?? []).filter((p) => p.kind !== 'project'));

	const form = new PolicyForm({
		set: (policy) => setProjectPolicy({ project, policy }),
		remove: () => deleteProjectPolicy(project),
		// The write itself started the listing's re-read.
		settled: () => fetchProjectPolicies(project),
		act: 'change this policy',
		rule: 'only an admin of the project may',
	});
</script>

<section class="flex flex-col gap-2">
	<p class="text-muted-foreground max-w-[78ch] text-sm">
		The project’s policy covers every table in all its warehouses, those added later included,
		unless the table or a namespace above it has a policy. <strong
			>One policy governs a table</strong
		>: its own, or else the nearest namespace’s, or else this one. That policy decides every
		setting: what it leaves empty is never filled in from a policy further up. {ALWAYS_KEPT}
	</p>

	{#if part === 'loading'}
		<Spinner label="Loading policies…" showLabel />
	{:else if part === 'denied'}
		<Alert.Root variant="info" size="sm" class="text-sm"
			><Alert.Title>{denied}</Alert.Title></Alert.Root
		>
	{:else if part === 'unavailable'}
		<Alert.Root variant="warning" size="sm" class="text-sm">
			<Alert.Title>
				The policies could not be read right now, so none is offered for editing: a save from an old
				read could overwrite one.
			</Alert.Title>
		</Alert.Root>
	{:else if policies}
		{#if form.editing}
			<PolicyFields
				bind:draft={form.draft}
				busy={form.busy}
				onsave={form.save}
				oncancel={form.cancel}
			/>
		{:else if ownPolicy}
			<div class="flex flex-wrap items-center gap-1.5">
				<PolicyBadges policy={ownPolicy} />
				{#if !declared}
					<Button variant="ghost" size="sm" onclick={() => form.edit(ownPolicy)}>Edit</Button>
					<Button
						variant="destructive"
						size="sm"
						disabled={form.busy}
						onclick={() => (form.removing = ownPolicy)}
					>
						<Trash2 size={12} /> Remove
					</Button>
				{/if}
			</div>
		{:else}
			<Empty.Root size="sm" align="start" layout="horizontal" class="py-1">
				<Empty.Title>
					No project policy: the estate’s defaults apply to every table that has no policy of its
					own and none on a namespace above it.
				</Empty.Title>
				{#if !declared}
					<Empty.Content>
						<Button variant="ghost" size="sm" onclick={() => form.edit(ownPolicy)}
							>Set policy</Button
						>
					</Empty.Content>
				{/if}
			</Empty.Root>
		{/if}
		{#if declared}
			<p class="text-muted-foreground text-sm">
				Git declares this project, so the catalog takes a change of its policy only from the
				identity that applies it.
			</p>
		{/if}
		{#if form.error}
			<Alert.Root live="assertive" variant="destructive" size="sm" class="text-sm"
				><Alert.Title>{form.error}</Alert.Title></Alert.Root
			>
		{/if}

		<h3 class="text-muted-foreground mt-3 text-xs">Table and namespace policies in this project</h3>
		{#if scopedPolicies.length === 0}
			<NothingHere>
				No table or namespace policy in this project{policies.warehouses.length === 0
					? ' (it has no warehouses yet)'
					: ''}.
			</NothingHere>
		{:else}
			<Table.Root>
				<Table.Header>
					<Table.Row>
						<Table.Head>Kind</Table.Head>
						<Table.Head>Name</Table.Head>
						<Table.Head>What it sets</Table.Head>
					</Table.Row>
				</Table.Header>
				<Table.Body>
					{#each scopedPolicies as p (`${p.kind}:${p.id}`)}
						<Table.Row>
							<Table.Cell>{capitalised(p.kind)}</Table.Cell>
							<Table.Cell>
								<Link
									class="text-foreground underline underline-offset-2"
									href={p.kind === 'table'
										? tableHref(project, p.id)
										: namespaceHref(project, p.id)}>{catalogPath(p.id)}</Link
								>
							</Table.Cell>
							<Table.Cell>
								<span class="flex flex-wrap gap-1.5"><PolicyBadges policy={p} /></span>
							</Table.Cell>
						</Table.Row>
					{/each}
				</Table.Body>
			</Table.Root>
		{/if}
	{/if}
</section>

<ConfirmWrite
	bind:about={form.removing}
	title={() => `Remove the maintenance policy of project ${project}?`}
	actionLabel={() => 'Remove'}
	busy={form.busy}
	onconfirm={form.remove}
>
	The estate’s defaults then govern every table that has no policy of its own and none on a
	namespace above it. They can delete old versions that this policy keeps.
</ConfirmWrite>
