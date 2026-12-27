<script lang="ts">
	// A graph drawn with Svelte Flow, with zoom controls. It fills its parent, which must have a height, or nothing shows.
	// Declare `nodeTypes` and `edgeTypes` once, because Svelte Flow needs the same object on every render.
	import { Background, BackgroundVariant, Controls, SvelteFlow } from '@xyflow/svelte';
	import type { Edge, EdgeTypes, NodeTypes } from '@xyflow/svelte';
	import FlowAutoFit from './FlowAutoFit.svelte';
	import FlowFocus from './FlowFocus.svelte';
	import FlowKeepInView from './FlowKeepInView.svelte';
	import type { Sized } from './sized.ts';

	type Props = {
		nodes: Sized[];
		edges: Edge[];
		nodeTypes: NodeTypes;
		edgeTypes: EdgeTypes;
		/** The graph is fitted again when this changes, so make it from the nodes' ids. */
		fitTrigger: string;
		/** The smallest zoom used to fit. */
		fitFloor: number;
		/** The node that a graph too large for the pane is drawn around, by its id. */
		fitAround: string;
		/** Moves one node to the middle. Pass a new object to move to the same node again. */
		focus?: { id: string } | null;
		/** The zoom buttons. */
		controls?: boolean;
	};

	let {
		nodes = $bindable(),
		edges = $bindable(),
		nodeTypes,
		edgeTypes,
		fitTrigger,
		fitFloor,
		fitAround,
		focus = null,
		controls = true,
		...rest
	}: Props & Record<string, unknown> = $props();
</script>

<div class="relative h-full w-full" data-slot="graph-canvas">
	<!-- The Tab key would stop at every node and edge, which Svelte Flow names by their ids; a node that opens something
	     holds its own link or button. A drawing is not edited, so no key deletes the node that was clicked. -->
	<SvelteFlow
		bind:nodes
		bind:edges
		{nodeTypes}
		{edgeTypes}
		nodesFocusable={false}
		edgesFocusable={false}
		deleteKey={null}
		{...rest}
	>
		<Background variant={BackgroundVariant.Dots} gap={16} />
		<!-- The lock lets nodes be moved, and none of the graphs lets them. -->
		{#if controls}<Controls showLock={false} />{/if}
		<FlowAutoFit trigger={fitTrigger} floor={fitFloor} around={fitAround} />
		<FlowFocus target={focus} />
		<FlowKeepInView />
	</SvelteFlow>
</div>
