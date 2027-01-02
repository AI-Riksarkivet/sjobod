<script lang="ts">
	// A lock that the project waits for, and what is missing of it.
	import { fetchLock, fetchLockManagers } from './locks.api.ts';
	import { missingBecause } from './words.ts';

	let {
		project,
		name,
		defined,
		manages,
		appoints,
	}: {
		project: string;
		name: string;
		defined: boolean;
		/** Whether the reader is a lock manager of the project, who alone may read where a lock lies. */
		manages: boolean;
		/** Whether the reader appoints the lock managers, who may read who they are too. */
		appoints: boolean;
	} = $props();

	const read = $derived(defined && manages ? fetchLock({ project, name }) : null);
	const managersRead = $derived(
		defined && (manages || appoints) ? fetchLockManagers(project) : null,
	);
	const answer = $derived(read?.current);
	const managers = $derived(managersRead?.current);
	const pending = $derived(
		(read !== null && answer === undefined) || (managersRead !== null && managers === undefined),
	);
</script>

<li class="text-sm">
	<strong>{name}</strong>
	{#if !pending}
		<span class="text-muted-foreground"
			>{missingBecause(
				defined,
				answer?.ok ? answer.data : undefined,
				managers?.ok ? managers.data : undefined,
			)}</span
		>
	{/if}
</li>
