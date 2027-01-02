<script lang="ts">
	// Picks a namespace or a table of the project for a lock to lie on.
	import { refusedInWords } from '#lib/people/refused.ts';
	import { idOf, isNamespace, nodeOf } from '#lib/sidebar/tree.ts';
	import WarehouseTree from '#lib/sidebar/WarehouseTree.svelte';
	import FormDialog from './FormDialog.svelte';
	import { placeLock, type Lock } from './locks.api.ts';
	import { placePath } from './words.ts';

	let { project, lock, onclose }: { project: string; lock: Lock; onclose: () => void } = $props();

	const name = $derived(lock.definition.name);
	let opened = $state<Record<string, boolean>>({});
	let node = $state<string | null>(null);

	const picked = $derived(
		node === null || node === nodeOf('warehouse', idOf(node))
			? null
			: { kind: isNamespace(node) ? ('namespace' as const) : ('table' as const), id: idOf(node) },
	);
	const there = $derived(
		lock.places.some(
			(place) => place.kind === picked?.kind && place.id === picked.id && !place.trashed,
		),
	);

	async function send(): Promise<string | null> {
		if (picked === null) return null;
		const res = await placeLock({ project, name, ...picked });
		return res.ok ? null : refusedInWords(res, `Locking ${placePath(picked)}`);
	}
</script>

<FormDialog
	title="Lock a place with {name}"
	explanation="Pick a namespace or a table. From then on only who the lock lets in can read or write rows there. Its owner and the project's admins are refused too."
	action="Lock it"
	ready={picked !== null && !there}
	{send}
	{onclose}
>
	<div class="h-72 overflow-y-auto rounded-md border p-2">
		<WarehouseTree
			scope={project}
			bind:chosen={opened}
			picked={node}
			onpick={(next) => (node = next)}
		/>
	</div>
	<p class="m-0 min-h-5 text-sm [overflow-wrap:anywhere]" aria-live="polite">
		{#if picked === null}
			<span class="text-muted-foreground"
				>{node === null
					? 'Nothing is picked yet.'
					: 'A lock cannot lie on a whole warehouse. Pick something in it.'}</span
			>
		{:else if there}
			The lock lies on <strong>{placePath(picked)}</strong> already.
		{:else}
			This locks <strong>{placePath(picked)}</strong>{picked.kind === 'namespace'
				? ' and everything in it, what is made there later included.'
				: '.'}
		{/if}
	</p>
</FormDialog>
