import { expect, test, type Page, type Route } from '@playwright/test';
import { tableFromArrays, tableToIPC } from 'apache-arrow';
import { openSettings } from '../page-settings';
import { mockMe, signIn, takeRights, TOKEN } from './session';
import { MOCK_CATALOG } from './ports';

// What everybody sees of a lock: on a table and a namespace under one, where rows are refused, and what is left out for who
// is not let in. The Locks page of a project is in `e2e/projects/project-locks.spec.ts`.

const TABLE = 'db1%24raw%24visits';
const ID = 'db1$raw$visits';
const PAGE = `/projects/acme/tables/${TABLE}`;
const ABSENT = { status: 404, body: { detail: 'none' } };

const PATIENTS = { name: 'patient-data', project: 'acme', uuid: 'u-1', lies: 'above' } as const;
const STUDY = { name: 'study', project: 'research', uuid: 'u-2', lies: 'source' } as const;
type Lock = { lies: 'own' | 'above' | 'source'; name?: string; project?: string; state?: string };

let token: string;
const seeded = (page: Page, routes: Record<string, unknown>) =>
	page.request.post(`${MOCK_CATALOG}/__mock/seed`, { data: { bearer: token, routes } });

const underLocks = (page: Page, locks: Lock[], kind = 'table', id = ID) =>
	page.request.post(`${MOCK_CATALOG}/__mock/labels`, {
		data: { bearer: token, objects: [{ kind, id, project: 'acme', locks }] },
	});

const json = (route: Route, body: unknown, status: number) =>
	route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });

/** Whether the door that reads rows admits the reader. */
const rows = (
	page: Page,
	admitted: boolean,
	refusal: object = { detail: `dex~e2e lacks can_read_data on ${ID}`, code: 15 },
) =>
	page.route('**/api/catalog/v1/table/*/query', (route) =>
		admitted
			? route.fulfill({
					contentType: 'application/vnd.apache.arrow.file',
					body: Buffer.from(tableToIPC(tableFromArrays({ name: ['Ada'] }), 'file')),
				})
			: json(route, refusal, 403),
	);

test.beforeEach(async ({ context, page }, testInfo) => {
	token = `${TOKEN.admin}:${testInfo.testId}`;
	await signIn(context, { token });
	await mockMe(page);
	await seeded(page, {
		'GET /management/v1/tables': { tables: [ID] },
		[`POST /v1/table/${TABLE}/describe`]: {
			version: 2,
			schema: { fields: [{ name: 'name', type: { type: 'utf8' }, nullable: true }] },
		},
		[`POST /v1/table/${TABLE}/stats`]: ABSENT,
		[`POST /v1/table/${TABLE}/tags/list`]: ABSENT,
		[`POST /v1/table/${TABLE}/branches/list`]: ABSENT,
		[`POST /v1/table/${TABLE}/index/list`]: ABSENT,
		[`GET /management/v1/table/${TABLE}/tasks`]: { trash: [] },
		[`POST /management/v1/table/${TABLE}/policy/describe`]: { kind: 'table', id: ID, set: false },
		[`GET /management/v1/table/${TABLE}/history`]: {
			table: ID,
			versions: [
				{
					version: 2,
					timestamp: '2026-12-20T10:00:00Z',
					operation: 'Delete',
					recorded_operation: 'delete',
					rows: 4,
					rows_changed: -2,
					predicate_hidden: true,
				},
				{ version: 1, timestamp: '2026-12-19T10:00:00Z', operation: 'Append' },
			],
		},
	});
});

test('the head of a table and of a namespace says it is locked, by which locks, from where, and whom to ask', async ({
	page,
}) => {
	const main = page.getByRole('main');
	await underLocks(page, [PATIENTS, STUDY, { lies: 'source' }]);
	await page.goto(PAGE);
	await expect(main.getByTestId('locked')).toHaveText('Locked');
	const locks = main.getByRole('list', { name: 'Locks on this table' }).getByRole('listitem');
	await expect(locks).toHaveText([
		/Lock patient-data lies on a namespace above this table\./,
		/Lock study of project research lies on or above a table whose files this one reads\./,
		/A lock lies on or above a table whose files this one reads\. You may not see its name\./,
	]);
	await expect(locks.getByRole('link', { name: 'patient-data' })).toHaveAttribute(
		'href',
		'/projects/acme/locks',
	);
	await expect(main.getByTestId('lock-standing')).toHaveText('You are let in.');

	// A creator whom the lock refuses may still rename in the namespace, and make nothing there.
	await underLocks(page, [{ ...PATIENTS, lies: 'own', state: 'locking' }], 'namespace', 'db1$raw');
	await takeRights(page, token, { deny: ['namespace db1$raw can_create_table'] });
	await page.goto('/projects/acme/namespaces/db1%24raw');
	await expect(main.getByTestId('locked')).toHaveText('Locked');
	await expect(main.getByRole('list', { name: 'Locks on this namespace' })).toContainText(
		/Lock patient-data lies on this namespace\.\s*Being locked/,
	);
	await expect(main.getByTestId('lock-standing')).toHaveText(
		/^A lock refuses you: you can neither make tables here nor reach the rows of its tables\. Ask a lock manager of project acme to let you in\./,
	);
	await page.goto(PAGE);
	const panel = await openSettings(page, 'Rename, protect or drop');
	await expect(panel.getByRole('button', { name: 'Drop table' })).toBeVisible();
	await expect(panel.getByLabel('Rename table to')).toBeVisible();
});

test('refused rows are laid to a lock only where the catalog tells it from a missing grant', async ({
	page,
}) => {
	const preview = page.getByRole('region', { name: 'Preview' });
	await rows(page, false);
	await underLocks(page, [PATIENTS]);
	// Reads the table but for the lock.
	await takeRights(page, token, { deny: [`table ${ID} can_read_data`] });
	await page.goto(`${PAGE}?tab=preview`);
	await expect(preview).toContainText('A lock keeps these rows from you');
	await expect(preview).toContainText('Lock patient-data lies on a namespace above this table.');
	await expect(preview).toContainText('owner of the table or an administrator does not help');
	await expect(preview).toContainText('Ask a lock manager of project acme to let you in.');

	await seeded(page, {
		[`POST /v1/table/${TABLE}/update`]: { status: 403, body: { detail: 'forbidden', code: 15 } },
	});
	const settings = await openSettings(page, 'Update or delete rows');
	await settings.getByLabel('Row filter').fill('id > 3');
	await settings.getByLabel('Column 1', { exact: true }).fill('name');
	await settings.getByLabel('New value 1').fill("'x'");
	await settings.getByRole('button', { name: 'Update rows' }).click();
	await expect(settings).toContainText(
		'that needs write access to it. The table is also locked, and a lock refuses owners and administrators too.',
	);

	// Holds no grant either, so that nothing tells whether the lock would let them in.
	await takeRights(page, token, {
		deny: [`table ${ID} can_read_data`, `table ${ID} can_be_notified`],
	});
	await page.reload();
	await expect(preview).toContainText('You have no access to the rows of this table');
	await expect(preview).toContainText('It is also locked');
	await expect(preview).not.toContainText('keeps these rows from you');

	// The rights were not read.
	await seeded(page, {
		'POST /management/v1/access/my-permissions': { status: 503, body: { detail: 'down' } },
	});
	await page.reload();
	await expect(preview).toContainText('Either the lock or missing access may be the reason');

	await page.unroute('**/api/catalog/v1/table/*/query');
	await rows(page, true);
	await page.reload();
	await expect(preview.getByRole('cell', { name: 'Ada' })).toBeVisible();
	await expect(page.getByTestId('locked')).toBeVisible();
});

test('a reader whom the project does not tell that it waits for its locks is told what the catalog says', async ({
	page,
}) => {
	const preview = page.getByRole('region', { name: 'Preview' });
	const standing = page.getByTestId('lock-standing');
	const waits = {
		type: 'https://lance.org/problems/projectwaitsforlockserror',
		code: 15,
		detail:
			"project 'acme' waits for the locks it expects, and until they stand nobody reads or writes rows in it",
	};
	await takeRights(page, token, { deny: [`table ${ID} can_read_data`] });
	await underLocks(page, [PATIENTS]);
	await rows(page, false, waits);
	await page.goto(PAGE);
	await page.getByRole('tab', { name: 'preview' }).click();
	await expect(preview).toContainText(waits.detail.slice(1));
	await expect(preview).not.toContainText('let you in');
	await expect(standing).toContainText(waits.detail.slice(1));
	await expect(standing).not.toContainText('refuses you');

	await seeded(page, {
		[`POST /v1/table/${TABLE}/update`]: { status: 403, body: waits },
	});
	await page.goto(PAGE);
	// Nothing tells it yet, so the page does not promise that being let in is enough.
	await expect(standing).toContainText('the project may still be waiting for its locks');
	const settings = await openSettings(page, 'Update or delete rows');
	await settings.getByLabel('Row filter').fill('id > 3');
	await settings.getByLabel('Column 1', { exact: true }).fill('name');
	await settings.getByLabel('New value 1').fill("'x'");
	await settings.getByRole('button', { name: 'Update rows' }).click();
	await expect(settings).toContainText(`Nothing was changed: ${waits.detail}.`);
	await expect(standing).toContainText(waits.detail.slice(1));

	// The project of the table a clone reads waits: no lock is listed, and the catalog names no reason.
	await underLocks(page, []);
	await page.unroute('**/api/catalog/v1/table/*/query');
	await rows(page, false);
	await page.goto(`${PAGE}?tab=preview`);
	await expect(preview).toContainText('You have access to this table');
	await expect(preview).toContainText('Whoever administers the lakehouse can tell');
	await expect(preview).not.toContainText("don't have read access");
});

test('what a lock leaves out or holds up is said where it would look like a fault', async ({
	page,
}) => {
	const main = page.getByRole('main');
	await underLocks(page, [PATIENTS]);
	await page.goto(`${PAGE}?tab=versions&version=2`);
	await expect(page.getByTestId('version-panel')).toContainText(
		'Which rows is not shown: the condition can hold values of rows, and you may not read them.',
	);

	// Somebody let in gets no key to the files either.
	await main.getByRole('tab', { name: 'connect' }).click();
	await expect(main.getByTestId('connect')).toContainText('The catalog gives nobody the files');
	await expect(main.getByTestId('connect-python')).toContainText('query_table');
	await expect(main.getByTestId('connect')).not.toContainText('lance.dataset');

	const waiting = 'a lock covers a table in it; the drop goes on once the lock is lifted';
	await seeded(page, {
		'GET /management/v1/warehouses/db1/trash?namespace=db1%24raw': {
			objects: [
				{
					kind: 'namespace',
					id: 'db1$raw$old',
					uuid: 'u-old',
					location: 's3://db1/old',
					dropped_by: 'dex~alice',
					dropped_at: '2026-12-20T10:00:00Z',
					expires_at: '2099-12-27T10:00:00Z',
					waiting,
				},
			],
		},
		'GET /management/v1/tables': { tables: [] },
	});
	await page.goto('/projects/acme/namespaces/db1%24raw');
	await expect(page.getByRole('table', { name: 'Dropped from this namespace' })).toContainText(
		`Not finished: ${waiting}.`,
	);

	const unfinished = 'the register of table db1$raw$visits is unfinished; retry within 15 minutes';
	await seeded(page, {
		[`POST /v1/table/${TABLE}/describe`]: {
			status: 409,
			body: {
				type: 'https://lance.org/problems/tablechangederror',
				code: 14,
				detail: unfinished,
			},
		},
	});
	await page.goto(PAGE);
	await expect(page.getByTestId('read-failed')).toHaveText(
		new RegExp(`^\\s*The table could not be read yet: ${unfinished.replaceAll('$', '\\$')}\\.`),
	);
});
