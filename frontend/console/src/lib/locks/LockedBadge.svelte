<script lang="ts">
	// The mark that a table or a namespace is locked, beside its name. It is the same for who is let in.
	import { LockKeyhole } from '@lucide/svelte';
	import { Badge } from '@ui-kit/core/badge';
	import type { LabelScope } from '#lib/data/labels.ts';
	import { locksOver } from './object-locks.svelte.ts';

	let { kind, id }: { kind: LabelScope; id: string } = $props();

	const over = locksOver(() => ({ kind, id }));
</script>

{#if over.locks.length > 0}
	<Badge variant="warning" class="before:hidden" data-testid="locked">
		<LockKeyhole aria-hidden="true" />Locked
	</Badge>
{/if}
