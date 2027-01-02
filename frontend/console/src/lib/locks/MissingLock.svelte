<script lang="ts">
	// A lock that the project waits for, and what is missing of it.
	import { fetchLock } from './locks.api.ts';
	import { missingBecause } from './words.ts';

	let {
		project,
		name,
		defined,
		manages,
	}: {
		project: string;
		name: string;
		defined: boolean;
		/** Whether the reader is a lock manager of the project, who alone may read where a lock lies. */
		manages: boolean;
	} = $props();

	const read = $derived(defined && manages ? fetchLock({ project, name }) : null);
	const answer = $derived(read?.current);
</script>

<li class="text-sm">
	<strong>{name}</strong>
	<span class="text-muted-foreground"
		>{missingBecause(defined, answer?.ok ? answer.data : undefined)}</span
	>
</li>
