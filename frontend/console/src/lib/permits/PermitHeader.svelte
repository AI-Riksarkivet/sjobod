<script lang="ts">
	// What a program has to send to act under a permit.
	import * as CodeBlock from '@ui-kit/core/code-block';
	import { Dialog } from '@ui-kit/core/dialog';
	import Moment from '#lib/Moment.svelte';
	import { principalLabel } from '#lib/remote/principal-names.svelte.ts';
	import type { Permit } from './permits.api.ts';

	let { permit }: { permit: Permit } = $props();

	const account = $derived(principalLabel(permit.account));
	const header = $derived(`x-lance-permit: ${permit.id}`);
</script>

<Dialog.Description>
	Until <Moment at={permit.ends_at} />, whoever runs <strong>{account.text}</strong> adds this header
	to each request it sends the lakehouse, beside the account's own token:
</Dialog.Description>
<CodeBlock.Root>
	<CodeBlock.Header>
		<CodeBlock.Title>Header</CodeBlock.Title>
		<CodeBlock.Actions>
			<CodeBlock.CopyButton value={header} label="header" />
		</CodeBlock.Actions>
	</CodeBlock.Header>
	<CodeBlock.Content code={header} aria-label="The header to send" />
</CodeBlock.Root>
<p class="text-muted-foreground m-0 text-sm">
	The id works only for this account. If others use the same agent, keep the id to yourself: with it
	they could work under your permit. The agent's tool must let you set a header of your own. Never
	give an agent your own sign-in. If it is refused, the account may have no access of its own yet:
	whoever manages the table can give it.
</p>
