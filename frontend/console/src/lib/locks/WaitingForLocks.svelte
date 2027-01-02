<script lang="ts">
	// On every page of a project that waits for its locks: that nobody reads or writes rows in it, and for which locks.
	import * as Alert from '@ui-kit/core/alert';
	import { askAgain } from '#lib/ask-again.ts';
	import Link, { TEXT_LINK } from '#lib/Link.svelte';
	import { plural } from '#lib/plural.ts';
	import { fetchProject } from '#lib/remote/warehouses.api.ts';
	import { projectHref } from '#lib/scope.ts';
	import { AND } from './words.ts';

	let {
		project,
		here,
	}: {
		project: string;
		/** Whether this is the Locks page, which says what is missing of each. */
		here: boolean;
	} = $props();

	const read = $derived(fetchProject(project));
	const answer = $derived(read.current);
	const expected = $derived(answer?.ok ? answer.data.expected_locks : null);
	const waits = $derived(expected?.waits === true);
	// Somebody else, or git, makes the lock that is missing, and nothing tells the console when.
	$effect(() => {
		if (waits) return askAgain(() => void read.refresh().catch(() => undefined));
	});
</script>

{#if expected?.waits}
	<div class="px-6 pt-4">
		<Alert.Root variant="warning" size="sm" live="polite" data-testid="project-waits">
			<Alert.Title>
				Nobody can read or write rows in this project yet. It waits for
				{plural(expected.missing.length, 'lock')}: {AND.format(expected.missing)}.
				{#if !here}
					What is missing is on the page <Link
						class={TEXT_LINK}
						href={projectHref(project, 'locks')}>Locks</Link
					>.
				{/if}
			</Alert.Title>
		</Alert.Root>
	</div>
{/if}
