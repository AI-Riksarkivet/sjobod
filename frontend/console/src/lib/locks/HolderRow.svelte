<script lang="ts">
	// Somebody a lock names, or a lock manager: who it is, and until when where that can end.
	import type { Snippet } from 'svelte';
	import { Badge } from '@ui-kit/core/badge';
	import { Subject } from '#lib/access/identity/index.ts';
	import DeclaredInGit from '#lib/data/DeclaredInGit.svelte';
	import Deadline from '#lib/data/Deadline.svelte';
	import Moment from '#lib/Moment.svelte';
	import type { LockHolder } from './locks.api.ts';
	import { holderSays, LOCK_IN_GIT_REASON } from './words.ts';

	let {
		holder,
		ends = false,
		actions = undefined,
	}: {
		holder: LockHolder;
		/** Whether it is somebody let in: says until when, or that there is no end. */
		ends?: boolean;
		/** What the reader can do about it. */
		actions?: Snippet;
	} = $props();

	const said = $derived(holderSays(holder, ends));
	const over = $derived(Boolean(holder.ends_at) && Date.parse(holder.ends_at ?? '') <= Date.now());
</script>

<li class="flex items-start gap-2 text-sm">
	<span class="flex min-h-7 min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1">
		<Subject value={holder.principal} />
		{#if ends}
			<span class="text-muted-foreground">
				{#if !holder.ends_at}with no end{:else if over}until <Moment
						at={holder.ends_at}
					/>{:else}until <Deadline at={holder.ends_at} />{/if}
			</span>
		{/if}
		{#if said}
			<Badge variant={said.tone === 'quiet' ? 'secondary' : 'warning'}>{said.words}</Badge>
		{/if}
		{#if holder.managed_by === 'git'}<DeclaredInGit reason={LOCK_IN_GIT_REASON} />{/if}
	</span>
	<span class="flex min-h-7 items-center">{@render actions?.()}</span>
</li>
