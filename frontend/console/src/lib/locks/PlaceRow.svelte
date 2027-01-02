<script lang="ts">
	// One place where a lock lies: a link to it where it has a page, what it is, and how far a change of it has come.
	import { Files } from '@lucide/svelte';
	import type { Snippet } from 'svelte';
	import { Badge } from '@ui-kit/core/badge';
	import DeclaredInGit from '#lib/data/DeclaredInGit.svelte';
	import { KIND_ICONS } from '#lib/kind-icons.ts';
	import Link from '#lib/Link.svelte';
	import { objectHref, type Scope } from '#lib/scope.ts';
	import type { LockPlace } from './locks.api.ts';
	import { LOCK_IN_GIT_REASON, opens, placePath, placeSays } from './words.ts';

	let {
		place,
		scope,
		actions = undefined,
	}: {
		place: LockPlace;
		/** The project under which the place's page opens. */
		scope: Scope;
		/** What the reader can do with it. */
		actions?: Snippet;
	} = $props();

	const Icon = $derived(place.kind === 'location' ? Files : KIND_ICONS[place.kind]);
</script>

<li class="flex items-start gap-2 text-sm">
	<Icon class="text-muted-foreground h-7 w-3.5 shrink-0" aria-hidden="true" />
	<span class="flex min-h-7 min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1">
		{#if place.kind !== 'location' && opens(place)}
			<Link
				class="[overflow-wrap:anywhere] underline-offset-2 hover:underline"
				href={objectHref(scope, place.kind, place.id)}>{placePath(place)}</Link
			>
		{:else}
			<span class={['[overflow-wrap:anywhere]', { 'font-mono text-xs': place.kind === 'location' }]}
				>{placePath(place)}</span
			>
		{/if}
		{#each placeSays(place) as { words, tone } (words)}
			{#if tone === 'warning'}<Badge variant="warning">{words}</Badge>{:else}
				<span class="text-muted-foreground">{words}</span>{/if}
		{/each}
		{#if place.managed_by === 'git'}<DeclaredInGit reason={LOCK_IN_GIT_REASON} />{/if}
	</span>
	<span class="flex min-h-7 items-center">{@render actions?.()}</span>
</li>
