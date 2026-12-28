import type { components } from '../src/lib/api/generated/catalog';

/** The catalog's answer for the statistics of a table with one fragment. */
export const tableStats = (rows: number, indices = 0) => ({
	num_rows: rows,
	total_bytes: 0,
	num_indices: indices,
	fragment_stats: {
		num_fragments: 1,
		num_small_fragments: 1,
		lengths: { min: rows, max: rows, mean: rows, p25: rows, p50: rows, p75: rows, p99: rows },
	},
});

export const FIGURES_DOOR = 'POST /management/v1/tables/figures';

/** Its answer for one table of a list. */
export const tableFigures = (
	name: string,
	{ rows, size, at }: { rows: number; size: ReturnType<typeof tableSize>; at: string },
): components['schemas']['TableFigures'] => ({ name, state: 'read', size, rows, committed_at: at });

/** Its answer for what a table takes, `inFiles` of it in blob files. */
export const tableSize = (bytes: number, { inFiles = 0, complete = true } = {}) => ({
	version: 1,
	bytes,
	blob_bytes: inFiles,
	complete,
});
