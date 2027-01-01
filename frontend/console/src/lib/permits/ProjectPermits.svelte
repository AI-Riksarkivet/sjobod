<script lang="ts">
	// The permits that reach an object of the project, for who administers it. Nobody else is told that there are any.
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { isEstateAdmin } from '#lib/estate-admin.ts';
	import Link, { TEXT_LINK } from '#lib/Link.svelte';
	import { gatesFor } from '#lib/remote/my-permissions.svelte.ts';
	import PermitList from './PermitList.svelte';

	let { project }: { project: string } = $props();

	const gates = gatesFor(() => ({ kind: 'project', id: project }), ['can_administer']);
	const mayRead = $derived(
		page.data.me !== null && (gates.may('can_administer') || isEstateAdmin(page.data.me)),
	);
</script>

{#if mayRead}
	<section
		class="flex flex-col gap-3 border-t pt-5"
		aria-labelledby="project-permits"
		data-testid="project-permits"
	>
		<div class="flex flex-col gap-1">
			<h2 id="project-permits" class="text-base">Permits</h2>
			<p class="text-muted-foreground m-0 max-w-[78ch] text-sm">
				With a permit an agent's machine account works for a person, on what that person names and
				for at most a day. These reach something in this project. People give their own on
				<Link class={TEXT_LINK} href={resolve('/permits')}>My permits</Link>.
			</p>
		</div>
		<PermitList {project} heading="h3">
			{#snippet none()}No agent may act for anybody here now.{/snippet}
		</PermitList>
	</section>
{/if}
