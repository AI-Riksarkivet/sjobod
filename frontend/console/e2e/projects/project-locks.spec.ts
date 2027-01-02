import { expect, test, type BrowserContext, type Locator, type Page } from '@playwright/test';
import { calls, seed } from '../mock-client';
import type { LocksSeed } from '../mock-locks';
import { MOCK_CATALOG } from '../ports';
import { pasteSubject } from '../principal-field';
import { ME_ADMIN, ME_MEMBER, signIn, TOKEN } from '../session';

// A project's Locks page: what is locked, who is let in, and who may change it.

const REPORTER = 'kubernetes~system:serviceaccount:agents:reporter';
const DAY = 86_400_000;
const daysFromNow = (days: number): string => new Date(Date.now() + days * DAY).toISOString();

const PROJECT = {
	project: 'acme',
	warehouses: [{ id: 'acme-wh', bucket: 'acme-wh', status: 'active' }],
	admins: null as string[] | null,
	expected_locks: null as object | null,
};
const NAMES = ['Carol', 'Dora', 'Eve', 'Fay', 'Gus', 'Hana', 'Ines'].map((name) => ({
	key: `dex~${name.toLowerCase()}`,
	display_name: name,
	email: null,
}));
const MANAGERS = [{ principal: 'dex~carol' }];
const PATIENTS = {
	name: 'patient-data',
	description: 'Says who somebody was treated by',
	places: [{ kind: 'namespace' as const, id: 'acme-wh$care' }],
	cleared: [{ principal: 'dex~dora', ends_at: daysFromNow(60) }],
};

let token: string;
const open = async (
	{ context, page }: { context: BrowserContext; page: Page },
	{
		me = ME_MEMBER,
		project = {},
		locks = {},
		path = '/projects/acme/locks',
	}: {
		me?: object;
		project?: Partial<typeof PROJECT>;
		locks?: Partial<LocksSeed>;
		path?: string;
	} = {},
): Promise<void> => {
	const world = { project: 'acme', manages: true, managers: MANAGERS, locks: [PATIENTS], ...locks };
	await signIn(context, { token });
	await page.request.post(`${MOCK_CATALOG}/__mock/locks`, { data: { bearer: token, ...world } });
	await seed(page, token, {
		'GET /management/v1/me': me,
		'GET /management/v1/projects/acme': { ...PROJECT, ...project },
		'POST /management/v1/access/my-permissions': {
			results: [
				{ kind: 'project', id: 'acme', permissions: { can_define_lock: world.manages === true } },
			],
		},
		'POST /management/v1/principals/names': { names: NAMES, complete: true },
		'GET /v1/namespace/acme-wh/list': { namespaces: ['care', 'raw'] },
		'POST /v1/namespace/acme-wh%24care/describe': { properties: {} },
		'GET /v1/namespace/acme-wh%24raw/list': { namespaces: [] },
		'GET /v1/namespace/acme-wh%24raw/table/list': { tables: ['visits'] },
	});
	await page.goto(path);
};

test.beforeEach(({ page: _ }, testInfo) => {
	token = `${TOKEN.member}:${testInfo.testId}`;
});

const lock = (page: Page, name = 'patient-data'): Locator =>
	page.getByRole('region', { name: `Lock ${name}` });
const list = (within: Page | Locator, name: string): Locator => within.getByRole('list', { name });
const row = (within: Page | Locator, name: string, text: string): Locator =>
	list(within, name).getByRole('listitem').filter({ hasText: text });

test('a lock manager reads where each lock lies, whom it lets in and until when', async ({
	context,
	page,
}) => {
	await open(
		{ context, page },
		{
			path: '/projects/acme',
			locks: {
				locks: [
					{
						...PATIENTS,
						places: [
							{ kind: 'namespace', id: 'acme-wh$care' },
							{ kind: 'table', id: 'acme-wh$raw$visits', state: 'locking' },
							{ kind: 'table', id: 'acme-wh$raw$wards', state: 'unlocking' },
							{ kind: 'table', id: 'acme-wh$raw$beds', trashed: true },
							{ kind: 'namespace', id: 'acme-wh$next', exists: false },
							{ kind: 'location', id: 's3://acme-wh/old/visits.lance' },
						],
						cleared: [
							{ principal: 'dex~dora', ends_at: daysFromNow(60) },
							{ principal: 'dex~eve', ends_at: daysFromNow(1) },
							{ principal: 'dex~fay', ends_at: daysFromNow(-1) },
							{ principal: 'dex~gus' },
							{ principal: 'dex~hana', state: 'adding' },
						],
						upkeep: [{ principal: REPORTER, state: 'adding' }],
					},
				],
				managers: [...MANAGERS, { principal: 'dex~ines', state: 'adding' }],
			},
		},
	);
	await page
		.getByRole('navigation', { name: 'Pages' })
		.getByRole('link', { name: 'Locks' })
		.click();
	await expect(page.getByRole('heading', { level: 1, name: 'Locks' })).toBeVisible();

	const it = lock(page);
	await expect(it).toContainText('Says who somebody was treated by');
	const places = 'Locked by patient-data';
	await expect(row(it, places, 'acme-wh › care')).toContainText('and everything in it');
	await expect(row(it, places, 'visits').first()).toContainText('Being locked');
	await expect(row(it, places, 'wards')).toContainText('Being lifted');
	await expect(row(it, places, 'beds')).toContainText('In the trash');
	await expect(row(it, places, 'acme-wh › next')).toContainText('Not made yet');
	await expect(row(it, places, 's3://acme-wh/old/visits.lance')).toContainText(
		'Files of a locked table that is gone',
	);

	const people = 'Let in by patient-data';
	await expect(row(it, people, 'Dora')).toContainText(/until .*in 60 days/);
	await expect(row(it, people, 'Dora')).not.toContainText('Ends soon');
	await expect(row(it, people, 'Eve')).toContainText('Ends soon');
	await expect(row(it, people, 'Fay')).toContainText('Ended');
	await expect(row(it, people, 'Gus')).toContainText('with no end');
	await expect(row(it, people, 'Hana')).toContainText('Being let in');
	await expect(row(it, 'Upkeep accounts of patient-data', 'reporter')).toContainText('Being added');
	await expect(list(page, 'Lock managers')).toContainText('Carol');
	await expect(row(page, 'Lock managers', 'Ines')).toContainText('Being added');
	await expect(page.getByRole('button', { name: /lock manager/i })).toHaveCount(0);
});

test('who is no lock manager sees which locks there are, and only an estate admin who manages them', async ({
	context,
	page,
}) => {
	const main = page.getByRole('main');
	await open({ context, page }, { project: { admins: ['user:bob'] }, locks: { manages: false } });
	await expect(lock(page)).toContainText('Says who somebody was treated by');
	await expect(main).toContainText('Only its lock managers see where a lock lies');
	await expect(list(page, 'Let in by patient-data')).toHaveCount(0);
	await expect(list(page, 'Lock managers')).toHaveCount(0);
	await expect(main.getByRole('button', { name: /^(New lock|Lock|Let|More|Appoint)/ })).toHaveCount(
		0,
	);

	await open(
		{ context, page },
		{
			me: ME_ADMIN,
			project: { admins: ['user:bob'] },
			locks: { manages: false, appoints: true },
		},
	);
	await expect(list(page, 'Lock managers')).toContainText('Carol');
	await expect(main.getByRole('button', { name: 'Appoint a lock manager' })).toBeVisible();
	await expect(main.getByRole('button', { name: 'New lock' })).toHaveCount(0);
	await expect(list(page, 'Let in by patient-data')).toHaveCount(0);
});

test('a lock manager makes a lock, and is told when a label has the name', async ({
	context,
	page,
}) => {
	await open({ context, page }, { locks: { locks: [] } });
	await page.request.post(`${MOCK_CATALOG}/__mock/labels`, {
		data: {
			bearer: token,
			definitions: [{ project: 'acme', name: 'pii', scope: ['table'], kind: 'marker' }],
		},
	});
	await page.getByRole('button', { name: 'New lock' }).click();
	const form = page.getByRole('dialog');
	await form.getByLabel('Name').fill('pii');
	await form.getByLabel('What it protects').fill('Salaries and contracts');
	await form.getByRole('button', { name: 'Make lock' }).click();
	await expect(form.getByRole('alert')).toContainText("'pii' is a label and stays one");
	await form.getByLabel('Name').fill('staff');
	await form.getByRole('button', { name: 'Make lock' }).click();
	await expect(lock(page, 'staff')).toContainText('Salaries and contracts');
	await expect(lock(page, 'staff')).toContainText('locks nothing yet');
});

test('a lock manager locks a table picked from the tree, and a refusal is shown in the door’s words', async ({
	context,
	page,
}) => {
	await open({ context, page });
	await lock(page).getByRole('button', { name: 'Lock a place with patient-data' }).click();
	const form = page.getByRole('dialog');
	const send = form.getByRole('button', { name: 'Lock it' });
	await expect(send).toBeDisabled();
	await form.getByRole('treeitem', { name: 'raw' }).click();
	await form.getByRole('treeitem', { name: 'visits' }).click();
	await expect(form).toContainText('acme-wh › raw › visits');

	const door = 'PUT /management/v1/projects/acme/locks/patient-data/places';
	const moving = 'the table is being moved; the lock holds, and the rest is done after the move';
	await seed(page, token, { [door]: { status: 409, body: { detail: moving, code: 14 } } });
	await send.click();
	await expect(form.getByRole('alert')).toContainText(moving);
	expect((await calls(page, token)).filter((c) => c.method === 'PUT')).toMatchObject([
		{ body: { kind: 'table', id: 'acme-wh$raw$visits' } },
	]);
});

test('a lock is lifted once the name of the place is typed, and a lift without an answer is not confirmed', async ({
	context,
	page,
}) => {
	const places = [
		{ kind: 'namespace' as const, id: 'acme-wh$care' },
		{ kind: 'table' as const, id: 'acme-wh$raw$visits' },
		{ kind: 'table' as const, id: 'acme-wh$raw$beds', trashed: true },
	];
	await open({ context, page }, { locks: { locks: [{ ...PATIENTS, places }] } });
	const lies = list(page, 'Locked by patient-data').getByRole('listitem');
	const lift = (place: string): Locator =>
		page.getByRole('button', { name: `Lift patient-data from ${place}` });

	const asked = page.getByRole('alertdialog');
	await lift('acme-wh › raw › beds').click();
	await expect(asked).toContainText('Nobody reads a table in the trash');
	await expect(asked).not.toContainText('can read and write rows there again');
	await asked.getByRole('button', { name: 'Cancel' }).click();

	await lift('acme-wh › raw › visits').click();
	const confirm = asked.getByRole('button', { name: 'Lift the lock' });
	await asked.getByRole('textbox').fill('visit');
	await expect(confirm).toBeDisabled();
	await asked.getByRole('textbox').fill('visits');
	await confirm.click();
	await expect(lies).toHaveCount(2);

	const door = 'DELETE /management/v1/projects/acme/locks/patient-data/places';
	await seed(page, token, { [door]: { status: 503, body: { detail: 'down' } } });
	await lift('acme-wh › care').click();
	await asked.getByRole('textbox').fill('care');
	await confirm.click();
	await expect(asked.getByRole('alert')).toContainText('Not confirmed: ');
	await asked.getByRole('button', { name: 'Cancel' }).click();
	await expect(lies).toHaveText([/care/, /beds/]);
});

test('a lock manager lets somebody in for a time, moves the end, and takes the clearance away', async ({
	context,
	page,
}) => {
	await open({ context, page });
	const it = lock(page);
	const people = 'Let in by patient-data';
	await it.getByRole('button', { name: 'Let somebody in past patient-data' }).click();
	const form = page.getByRole('dialog');
	await pasteSubject(page, form, 'Who', 'dex~hana', 'Hana');
	await form.getByLabel('For how long').click();
	await page.getByRole('option', { name: '7 days' }).click();
	await form.getByRole('button', { name: 'Let in' }).click();
	await expect(row(it, people, 'Hana')).toContainText('in 7 days');

	const move = it.getByRole('button', { name: 'Change when Hana’s clearance ends' });
	await move.click();
	await form.getByLabel('For how long').click();
	await page.getByRole('option', { name: 'Until a day you choose' }).click();
	const save = form.getByRole('button', { name: 'Change the end' });
	await expect(save).toBeDisabled();
	for (const day of ['2020-01-01', '202700-01-01']) {
		await form.getByLabel('Last day').fill(day);
		await expect(save).toBeDisabled();
	}
	await form.getByLabel('Last day').fill(daysFromNow(40).slice(0, 10));
	await form.getByRole('button', { name: 'Change the end' }).click();
	await expect(row(it, people, 'Hana')).toContainText(/in 4[01] days/);

	await move.click();
	await form.getByLabel('For how long').click();
	await page.getByRole('option', { name: 'With no end' }).click();
	await form.getByRole('button', { name: 'Change the end' }).click();
	await expect(row(it, people, 'Hana')).toContainText('with no end');

	await it.getByRole('button', { name: 'Take Hana’s clearance away' }).click();
	const asked = page.getByRole('alertdialog');
	await expect(asked).toContainText('from the next request');
	await asked.getByRole('button', { name: 'Take away' }).click();
	await expect(row(it, people, 'Hana')).toHaveCount(0);
	await expect(row(it, people, 'Dora')).toBeVisible();
});

test('what the reader may do is asked again after each change of a lock', async ({
	context,
	page,
}) => {
	const standing = page.getByTestId('lock-standing');
	const mayReach = (yes: boolean) =>
		seed(page, token, {
			'POST /management/v1/access/my-permissions': {
				results: [
					{ kind: 'project', id: 'acme', permissions: { can_define_lock: true } },
					{
						kind: 'namespace',
						id: 'acme-wh$care',
						permissions: { can_rename_within: true, can_create_table: yes },
					},
				],
			},
		});
	await open(
		{ context, page },
		{ me: ME_ADMIN, locks: { appoints: true, locks: [PATIENTS, { name: 'staff' }] } },
	);
	await page.request.post(`${MOCK_CATALOG}/__mock/labels`, {
		data: {
			bearer: token,
			objects: [
				{
					kind: 'namespace',
					id: 'acme-wh$care',
					project: 'acme',
					locks: [{ name: 'patient-data', project: 'acme', uuid: 'u-1', lies: 'own' }],
				},
			],
		},
	});
	await mayReach(false);
	await page.goto('/projects/acme/namespaces/acme-wh%24care');
	await expect(standing).toContainText('A lock refuses you');

	const form = page.getByRole('dialog');
	const sure = page.getByRole('alertdialog');
	const changes = [
		async () => {
			await page.getByRole('button', { name: 'Let somebody in past patient-data' }).click();
			await pasteSubject(page, form, 'Who', 'dex~hana', 'Hana');
			await form.getByRole('button', { name: 'Let in' }).click();
			await expect(row(page, 'Let in by patient-data', 'Hana')).toBeVisible();
		},
		async () => {
			await page.getByRole('button', { name: 'Take Hana’s clearance away' }).click();
			await sure.getByRole('button', { name: 'Take away' }).click();
			await expect(row(page, 'Let in by patient-data', 'Hana')).toHaveCount(0);
		},
		async () => {
			await page.getByRole('button', { name: 'Appoint a lock manager' }).click();
			await pasteSubject(page, form, 'Who', 'dex~ines', 'Ines');
			await form.getByRole('button', { name: 'Appoint' }).click();
			await expect(row(page, 'Lock managers', 'Ines')).toBeVisible();
		},
		async () => {
			await page.getByRole('button', { name: 'More for staff' }).click();
			await page.getByRole('menuitem', { name: 'Delete lock…' }).click();
			await sure.getByRole('textbox').fill('staff');
			await sure.getByRole('button', { name: 'Delete lock' }).click();
			await expect(lock(page, 'staff')).toHaveCount(0);
		},
	];
	let reaches = false;
	for (const change of changes) {
		reaches = !reaches;
		await page.getByRole('main').getByRole('link', { name: 'patient-data' }).click();
		await expect(lock(page)).toBeVisible();
		await mayReach(reaches);
		await change();
		await page.goBack();
		await expect(standing).toContainText(reaches ? 'You are let in.' : 'A lock refuses you');
	}
});

test('an estate admin appoints a lock manager, and the last one stays while a lock lies somewhere', async ({
	context,
	page,
}) => {
	await open(
		{ context, page },
		{
			me: ME_ADMIN,
			project: { admins: [] },
			locks: { manages: false, appoints: true },
		},
	);
	const managers = 'Lock managers';
	await page.getByRole('button', { name: 'Remove lock manager Carol' }).click();
	await page.getByRole('alertdialog').getByRole('button', { name: 'Remove' }).click();
	await expect(page.getByRole('alert')).toContainText(
		"dex~carol is the last lock manager of project 'acme', in which a lock lies; appoint another first",
	);

	await page.getByRole('button', { name: 'Appoint a lock manager' }).click();
	const form = page.getByRole('dialog');
	await pasteSubject(page, form, 'Who', 'dex~ines', 'Ines');
	await form.getByRole('button', { name: 'Appoint' }).click();
	await expect(row(page, managers, 'Ines')).toBeVisible();
	await page.getByRole('button', { name: 'Remove lock manager Carol' }).click();
	await page.getByRole('alertdialog').getByRole('button', { name: 'Remove' }).click();
	await expect(row(page, managers, 'Carol')).toHaveCount(0);
});

test('a project that waits for its locks says so on every page, and what is missing on its Locks page', async ({
	context,
	page,
}) => {
	const expected = {
		names: ['patient-data', 'staff'],
		missing: ['patient-data', 'staff'],
		waits: true,
	};
	await open(
		{ context, page },
		{
			path: '/projects/acme/members',
			project: { expected_locks: expected },
			locks: { locks: [{ name: 'patient-data' }] },
		},
	);
	const waits = page.getByTestId('project-waits');
	await expect(waits).toContainText('Nobody can read or write rows in this project yet');
	await expect(waits).toContainText('patient-data and staff');
	await waits.getByRole('link', { name: 'Locks' }).click();

	await expect(page.getByRole('heading', { level: 1, name: 'Locks' })).toBeVisible();
	await expect(waits).toHaveCount(1);
	await expect(row(page, 'Locks it waits for', 'patient-data')).toContainText(
		'It lies nowhere yet',
	);
	await expect(row(page, 'Locks it waits for', 'staff')).toContainText('It is not made yet');

	await seed(page, token, {
		'GET /management/v1/projects/acme': {
			...PROJECT,
			expected_locks: { ...expected, missing: [], waits: false },
		},
	});
	await lock(page).getByRole('button', { name: 'Lock a place with patient-data' }).click();
	await page.getByRole('dialog').getByRole('treeitem', { name: 'raw' }).click();
	await page.getByRole('dialog').getByRole('button', { name: 'Lock it' }).click();
	await expect(row(page, 'Locked by patient-data', 'raw')).toBeVisible();
	await expect(waits).toHaveCount(0);

	// Who the managers are is not for every member to know, and a project without one waits for that too.
	const project = { admins: [], expected_locks: { ...expected, missing: ['patient-data'] } };
	const awaited = row(page, 'Locks it waits for', 'patient-data');
	await open({ context, page }, { project, locks: { manages: false, managers: [] } });
	await expect(awaited).toContainText(
		'The project has no lock manager, or the lock does not lie everywhere it has to yet.',
	);
	const appoints = { manages: false, appoints: true };
	await open({ context, page }, { me: ME_ADMIN, project, locks: { ...appoints, managers: [] } });
	await expect(awaited).toContainText('The project has no lock manager.');
	await open({ context, page }, { me: ME_ADMIN, project, locks: appoints });
	await expect(awaited).toContainText('It does not lie everywhere it has to yet.');
});

test('what git declares of a lock has no control, and what a person added to it has', async ({
	context,
	page,
}) => {
	await open(
		{ context, page },
		{
			locks: {
				locks: [
					{
						...PATIENTS,
						managed_by: 'git',
						places: [{ kind: 'namespace', id: 'acme-wh$care', managed_by: 'git' }],
						cleared: [{ principal: 'dex~dora', managed_by: 'git' }, { principal: 'dex~eve' }],
					},
				],
			},
		},
	);
	const it = lock(page);
	await expect(it.getByText('Declared in git').first()).toBeVisible();
	await expect(row(it, 'Let in by patient-data', 'Eve').getByRole('button')).not.toHaveCount(0);
	for (const declared of [
		row(it, 'Locked by patient-data', 'care'),
		row(it, 'Let in by patient-data', 'Dora'),
	]) {
		await expect(declared).toContainText('Declared in git');
		await expect(declared.getByRole('button', { name: /^(Lift|Take|Change)/ })).toHaveCount(0);
	}
	await it.getByRole('button', { name: 'More for patient-data' }).click();
	await expect(page.getByRole('menuitem')).toHaveText(['Name an upkeep account…']);
});

test('a lock manager without a grant is told why a table opens nothing', async ({
	context,
	page,
}) => {
	await open({ context, page }, { path: '/projects/acme/tables/acme-wh%24raw%24visits' });
	const main = page.getByRole('main');
	await expect(main).toContainText(
		'As a lock manager of this project you see the names of its tables',
	);
	await expect(main).not.toContainText('does not exist');
	await main.getByRole('link', { name: 'Locks' }).click();
	await expect(page).toHaveURL('/projects/acme/locks');
});

test('a lock manager renames a lock, names its upkeep account, and deletes it once it lies nowhere', async ({
	context,
	page,
}) => {
	await open({ context, page });
	const choose = async (name: string, item: string): Promise<void> => {
		await page.getByRole('button', { name: `More for ${name}` }).click();
		await page.getByRole('menuitem', { name: item }).click();
	};
	const form = page.getByRole('dialog');

	// The field for a person says what it cannot offer, and asks for a key as every other text here does.
	await lock(page).getByRole('button', { name: 'Let somebody in past patient-data' }).click();
	await expect(form).toContainText(
		'You cannot see who is in project acme. Paste the key of whoever you mean. It looks like dex~alice.',
	);
	await expect(form).not.toContainText(/\bid\b/);
	await form.getByRole('button', { name: 'Cancel' }).click();

	await choose('patient-data', 'Name an upkeep account…');
	await form.getByLabel('Machine account').fill(REPORTER);
	await form.getByRole('button', { name: 'Name it' }).click();
	await expect(list(page, 'Upkeep accounts of patient-data')).toContainText('reporter');

	await choose('patient-data', 'Rename…');
	await form.getByLabel('New name').fill('patients');
	await form.getByRole('button', { name: 'Rename lock' }).click();
	await expect(row(page, 'Locked by patients', 'care')).toBeVisible();
	await expect(lock(page)).toHaveCount(0);

	const asked = page.getByRole('alertdialog');
	const end = async (): Promise<void> => {
		await choose('patients', 'Delete lock…');
		await asked.getByRole('textbox').fill('patients');
		await asked.getByRole('button', { name: 'Delete lock' }).click();
	};
	await end();
	await expect(asked.getByRole('alert')).toContainText('lift it from each first');
	await asked.getByRole('button', { name: 'Cancel' }).click();
	await page.getByRole('button', { name: 'Lift patients from acme-wh › care' }).click();
	await asked.getByRole('textbox').fill('care');
	await asked.getByRole('button', { name: 'Lift the lock' }).click();
	await expect(list(page, 'Locked by patients')).toHaveCount(0);
	await end();
	await expect(page.getByText('This project has no lock.')).toBeVisible();
});
