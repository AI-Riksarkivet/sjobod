<script lang="ts">
	// The permits the signed-in person gave, and the one place to give another.
	import { KeyRound } from '@lucide/svelte';
	import PageHead from '#lib/PageHead.svelte';
	import GivePermit from '#lib/permits/GivePermit.svelte';
	import PermitList from '#lib/permits/PermitList.svelte';
	import { fetchPermits } from '#lib/permits/permits.api.ts';

	const read = fetchPermits({ project: null, older: 0 });
	const answer = $derived(read.current);
	/** The accounts given a permit before, the latest first. */
	const accounts = $derived(
		answer?.ok ? [...new Set(answer.data.permits.map(({ account }) => account))] : [],
	);
</script>

<svelte:head><title>My permits · Sjöbod</title></svelte:head>

<div class="flex w-full flex-col gap-5 px-6 py-6">
	<PageHead icon={KeyRound} name="My permits">
		A permit lets an agent's machine account work for you, on the tables and namespaces you name and
		for at most a day. What it writes is recorded as written by the account, for you.
		{#snippet actions()}
			{#if answer?.ok}<GivePermit {accounts} />{/if}
		{/snippet}
	</PageHead>
	<PermitList heading="h2">
		{#snippet none()}No agent may act for you now.{/snippet}
	</PermitList>
</div>
