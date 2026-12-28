/** The row count, size and last commit time of many tables, for the rows of a list, read in one request. */
import * as v from 'valibot';
import type { components } from '#lib/api/generated/catalog.ts';
import type { ApiResult } from '#lib/api/client.ts';
import { mirrors } from '#lib/api/mirrors.ts';
import { catalogJSON, parsed } from '#lib/doors.ts';
import { query } from '#lib/reads.svelte.ts';
import { askWhileBusy } from '#lib/while-busy.ts';
import { TableSizeSchema } from '../catalog.ts';

/** The most tables the catalog answers in one request. */
export const TABLES_A_READ = 100;

const TableFiguresSchema = mirrors<components['schemas']['TableFigures']>()(
	v.object({
		name: v.string(),
		/** `declared` is a table that holds no version yet. */
		state: v.picklist(['read', 'declared', 'unreadable', 'not_found']),
		size: v.optional(v.nullable(TableSizeSchema)),
		rows: v.optional(v.nullable(v.number())),
		committed_at: v.optional(v.nullable(v.string())),
	}),
);
export type TableFigures = v.InferOutput<typeof TableFiguresSchema>;

const ListingSchema = v.object({ tables: v.array(TableFiguresSchema) });

/** The figures by table name, of at most {@link TABLES_A_READ} tables. */
export const fetchTableFigures = query(
	v.array(v.string()),
	async (tables): Promise<ApiResult<ReadonlyMap<string, TableFigures>>> => {
		const answer = parsed(
			await askWhileBusy(() =>
				catalogJSON('/management/v1/tables/figures', {
					method: 'POST',
					body: JSON.stringify({ tables }),
				}),
			),
			ListingSchema,
		);
		if (!answer.ok) return answer;
		return { ...answer, data: new Map(answer.data.tables.map((table) => [table.name, table])) };
	},
);
