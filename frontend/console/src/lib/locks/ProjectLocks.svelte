<script lang="ts">
	// A project's locks: what is locked and who is let in, what the project still waits for, and who manages the locks.
	import { Plus, UserPlus } from '@lucide/svelte';
	import { page } from '$app/state';
	import { Button } from '@ui-kit/core/button';
	import { Spinner } from '@ui-kit/core/spinner';
	import { fetchLabelDefinitions } from '#lib/data/remote/labels.api.ts';
	import { isEstateAdmin } from '#lib/estate-admin.ts';
	import { headActions } from '#lib/list/list-head.svelte.ts';
	import { ListView } from '#lib/list/list-view.svelte.ts';
	import ListBar from '#lib/list/ListBar.svelte';
	import Pager from '#lib/list/Pager.svelte';
	import NothingHere from '#lib/NothingHere.svelte';
	import ReadFailed from '#lib/ReadFailed.svelte';
	import { gatesFor } from '#lib/remote/my-permissions.svelte.ts';
	import { fetchProject } from '#lib/remote/warehouses.api.ts';
	import LockCard from './LockCard.svelte';
	import LockManagers from './LockManagers.svelte';
	import MissingLock from './MissingLock.svelte';
	import NewLock from './NewLock.svelte';

	let { project }: { project: string } = $props();

	const gates = gatesFor(
		() => ({ kind: 'project', id: project }),
		['can_define_lock', 'can_read_assignments'],
	);
	const manages = $derived(gates.may('can_define_lock'));
	const judged = $derived(gates.of('can_define_lock') !== 'pending');
	const appoints = $derived(isEstateAdmin(page.data.me));

	const read = $derived(fetchLabelDefinitions(project));
	const answer = $derived(read.current);
	const locks = $derived(
		(answer?.ok ? answer.data : [])
			.filter((d) => d.locked)
			.sort((a, b) => a.name.localeCompare(b.name)),
	);
	const names = $derived(locks.map(({ name }) => name));

	const projectRead = $derived(fetchProject(project));
	const projectAnswer = $derived(projectRead.current);
	const expected = $derived(projectAnswer?.ok ? projectAnswer.data.expected_locks : null);

	const view = new ListView();
	const kept = $derived.by(() => {
		const q = view.q.toLowerCase();
		return locks.filter((d) => `${d.name} ${d.description ?? ''}`.toLowerCase().includes(q));
	});
	const size = $derived(view.pagination.pageSize);
	const pages = $derived(Math.max(1, Math.ceil(kept.length / size)));
	const at = $derived(Math.min(view.pagination.pageIndex, pages - 1));

	let making = $state(false);
	let appointing = $state(false);
	headActions(() => buttons);
</script>

{#snippet buttons()}
	{#if manages}
		<Button onclick={() => (making = true)}><Plus aria-hidden="true" /> New lock</Button>
	{:else if judged && appoints}
		<Button onclick={() => (appointing = true)}
			><UserPlus aria-hidden="true" /> Appoint a lock manager</Button
		>
	{/if}
{/snippet}

<div class="flex flex-col gap-5 text-sm">
	{#if answer === undefined || !judged}
		<Spinner label="Reading the locks…" showLabel />
	{:else if !answer.ok && [403, 404].includes(answer.status)}
		<NothingHere
			>The locks of this project are for its members and its lock managers to see.</NothingHere
		>
	{:else if !answer.ok}
		<ReadFailed
			what="The locks"
			failure={answer}
			onretry={() => void read.refresh().catch(() => undefined)}
		/>
	{:else}
		{#if expected?.waits}
			<section class="flex flex-col gap-2" aria-labelledby="awaited">
				<h2 id="awaited" class="m-0 text-base">What the project waits for</h2>
				<ul class="m-0 flex list-none flex-col gap-1 p-0" aria-label="Locks it waits for">
					{#each expected.missing as name (name)}
						<MissingLock {project} {name} defined={names.includes(name)} {manages} {appoints} />
					{/each}
				</ul>
				<p class="text-muted-foreground m-0 max-w-[78ch]">
					{#if manages}
						Make each lock and lock the places it is for. The project opens as soon as all of them
						lie where they should.
					{:else}
						A lock manager of the project makes each lock and chooses where it lies. The project
						opens as soon as all of them lie where they should.
					{/if}
				</p>
			</section>
		{/if}

		<section class="flex flex-col gap-3" aria-label="Locks">
			{#if locks.length === 0}
				<NothingHere>This project has no lock.</NothingHere>
			{:else}
				{#if locks.length > 5}
					<ListBar {view} noun="lock" kept={kept.length} total={locks.length} />
				{/if}
				{#if kept.length === 0}
					<NothingHere>No lock of this project matches “{view.q}”.</NothingHere>
				{/if}
				{#each kept.slice(at * size, (at + 1) * size) as definition (definition.uuid)}
					<LockCard
						{project}
						{definition}
						{manages}
						searchable={gates.may('can_read_assignments')}
					/>
				{/each}
				<Pager page={at} {pages} onturn={(to) => view.turn({ pageIndex: to, pageSize: size })} />
			{/if}
			{#if !manages}
				<p class="text-muted-foreground m-0 max-w-[78ch]">
					Only its lock managers see where a lock lies and who is let in, and change it.{appoints
						? ''
						: ' An estate admin appoints them.'}
				</p>
			{/if}
		</section>

		{#if manages || appoints}
			<LockManagers {project} {appoints} bind:appointing first={manages} />
		{/if}
	{/if}
</div>

{#if making}
	<NewLock {project} {names} onclose={() => (making = false)} />
{/if}
