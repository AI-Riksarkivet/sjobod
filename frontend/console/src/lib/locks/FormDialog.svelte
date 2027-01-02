<script lang="ts">
	// A dialog around a form that makes one write. Mount it to open it. It stays open while the write is out and after a
	// refusal, which it shows.
	import type { Snippet } from 'svelte';
	import * as Alert from '@ui-kit/core/alert';
	import { Button } from '@ui-kit/core/button';
	import { Dialog } from '@ui-kit/core/dialog';
	import { unlessBusy } from '#lib/unless-busy.ts';

	let {
		title,
		explanation,
		action,
		ready,
		send,
		onclose,
		children,
	}: {
		title: string;
		explanation: string;
		action: string;
		/** Whether the form can be sent as it is filled in. */
		ready: boolean;
		/** Makes the write, and answers why it failed or `null`. */
		send: () => Promise<string | null>;
		/** After the write, and when the reader leaves without it. */
		onclose: () => void;
		children: Snippet;
	} = $props();

	let busy = $state(false);
	let problem = $state<string | null>(null);

	async function submit(): Promise<void> {
		if (busy || !ready) return;
		busy = true;
		problem = null;
		try {
			problem = await send();
			if (problem === null) onclose();
		} finally {
			busy = false;
		}
	}
</script>

<Dialog.Root
	bind:open={
		() => true,
		unlessBusy(
			() => busy,
			(open) => {
				if (!open) onclose();
			},
		)
	}
>
	<Dialog.Content class="max-h-[calc(100dvh-2rem)] overflow-y-auto">
		<Dialog.Title>{title}</Dialog.Title>
		<Dialog.Description>{explanation}</Dialog.Description>
		<form
			class="flex min-w-0 flex-col gap-4"
			onsubmit={(event) => {
				event.preventDefault();
				void submit();
			}}
		>
			{@render children()}
			{#if problem}
				<Alert.Root live="assertive" variant="destructive" size="sm"
					><Alert.Title>{problem}</Alert.Title></Alert.Root
				>
			{/if}
			<div class="flex justify-end gap-2">
				<Button type="button" variant="ghost" disabled={busy} onclick={onclose}>Cancel</Button>
				<Button type="submit" disabled={busy || !ready}>{action}</Button>
			</div>
		</form>
	</Dialog.Content>
</Dialog.Root>
