<script lang="ts">
	// The locks of a project, whom each lets in, and who manages them.
	import { LockKeyhole } from '@lucide/svelte';
	import { page } from '$app/state';
	import { PROJECT_PAGE_NAMES } from '#lib/catalog-trail.ts';
	import { listHead } from '#lib/list/list-head.svelte.ts';
	import ProjectLocks from '#lib/locks/ProjectLocks.svelte';
	import PageHead from '#lib/PageHead.svelte';

	const project = $derived(page.params.project ?? '');
	const head = listHead();
</script>

<svelte:head><title>{PROJECT_PAGE_NAMES.locks} · {project} · Sjöbod</title></svelte:head>

<div class="flex w-full flex-col gap-4 px-6 py-6">
	<PageHead icon={LockKeyhole} name={PROJECT_PAGE_NAMES.locks}>
		{#snippet actions()}{@render head.actions?.()}{/snippet}
		Where a lock lies in project <strong>{project}</strong>, only the people it lets in can read or
		write rows. Owners and admins are refused too.
	</PageHead>
	{#key project}
		<ProjectLocks {project} />
	{/key}
</div>
