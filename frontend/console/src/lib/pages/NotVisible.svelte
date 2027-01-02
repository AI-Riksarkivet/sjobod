<script lang="ts">
	// In the place of a table or a namespace that the catalog does not show the reader. It answers a missing one and a
	// hidden one alike, so the text says both, except to a lock manager who is no member of the project: the lists name
	// every table to them.
	import type { Snippet } from 'svelte';
	import * as Empty from '@ui-kit/core/empty';
	import { catalogPath } from '#lib/catalog-trail.ts';
	import { seesAsMember } from '#lib/catalog.ts';
	import Link, { TEXT_LINK } from '#lib/Link.svelte';
	import { gatesFor } from '#lib/remote/my-permissions.svelte.ts';
	import { fetchProject } from '#lib/remote/warehouses.api.ts';
	import { projectHref, type Scope } from '#lib/scope.ts';

	let {
		scope,
		kind,
		id,
		children = undefined,
	}: {
		scope: Scope;
		kind: 'table' | 'namespace';
		id: string;
		/** Where the reader can go from here. */
		children?: Snippet;
	} = $props();

	const read = $derived(scope === null ? null : fetchProject(scope));
	const answer = $derived(read?.current);
	/** Whether the reader is shown the project and is no member of it; `null` until it is known. */
	const outside = $derived.by((): boolean | null => {
		if (scope === null) return false;
		if (answer === undefined) return null;
		return answer.ok && !seesAsMember(answer.data);
	});
	const gates = gatesFor(
		() => (scope !== null && outside === true ? { kind: 'project', id: scope } : null),
		['can_define_lock'],
	);
	const gate = $derived(outside === false ? 'refused' : gates.of('can_define_lock'));
</script>

{#if gate !== 'pending'}
	<Empty.Root size="sm" align="start" data-testid="{kind}-not-visible">
		<Empty.Title>
			{#if scope !== null && gate === 'allowed'}
				As a lock manager of this project you see the names of its {kind}s, and not what is in them
				without a grant. You lock and let people in under <Link
					class={TEXT_LINK}
					href={projectHref(scope, 'locks')}>Locks</Link
				>.
			{:else}
				No {kind}
				{catalogPath(id)} that you can see: it does not exist, or you hold no grant on it.
			{/if}
		</Empty.Title>
		{#if children}<Empty.Content>{@render children()}</Empty.Content>{/if}
	</Empty.Root>
{/if}
