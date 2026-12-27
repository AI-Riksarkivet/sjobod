import { Position, type Node } from '@xyflow/svelte';

/** A node with its size and its two handles known before it is drawn. */
export type Sized<N extends Node = Node> = N & Required<Pick<Node, 'measured' | 'handles'>>;

/**
 * What a node of `width` by `height` pixels tells Svelte Flow about itself. Without `measured` it is hidden until it has
 * been measured. Without `handles` its edges are missing when it joins a graph already on view: Svelte Flow 2.1 finds the
 * handles as it measures, but draws the edges again only if the size it measured is another.
 */
export const sized = (size: { width: number; height: number }) => ({
	measured: size,
	handles: [
		{ type: 'target' as const, position: Position.Left, x: 0, y: size.height / 2 },
		{ type: 'source' as const, position: Position.Right, x: size.width, y: size.height / 2 },
	],
});
