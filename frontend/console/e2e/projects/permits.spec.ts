import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import type { components } from '../../src/lib/api/generated/catalog';
import { calls, postsTo, seed } from '../mock-client';
import { pasteSubject } from '../principal-field';
import { ME_ADMIN, ME_MEMBER, signIn, TOKEN } from '../session';

// The permits a person gives machine accounts, on My permits and on a project's Access page.

type Permit = components['schemas']['PermitView'];

const DOOR = '/management/v1/permits';
const REPORTER = 'kubernetes~system:serviceaccount:agents:reporter';
const ID = '0198c3a1-0000-4000-8000-00000000000a';

const hoursFromNow = (hours: number): string =>
	new Date(Date.now() + hours * 3_600_000).toISOString();

const permit = (more: Partial<Permit> = {}): Permit => ({
	id: ID,
	person: 'alice',
	account: REPORTER,
	state: 'standing',
	made_at: hoursFromNow(-1),
	ends_at: hoursFromNow(3),
	ended: null,
	objects: [{ kind: 'table', uuid: 'u-orders', name: 'acme-wh$raw$orders', rung: 'writer' }],
	objects_not_shown: 0,
	...more,
});
const listed = (...permits: Permit[]) => ({ permits, page_token: null });
const ended = (how: 'person' | 'administrator', by: string): Partial<Permit> => ({
	state: 'ended',
	ended: { at: hoursFromNow(0), how, by },
});

async function open(
	{ context, page }: { context: BrowserContext; page: Page },
	token: string,
	path: string,
	routes: Record<string, unknown>,
): Promise<void> {
	await signIn(context, { token });
	await seed(page, token, { 'GET /management/v1/me': ME_MEMBER, ...routes });
	await page.goto(path);
}

/** Names `name` in the form's `nth` row. */
async function nameObject(page: Page, nth: number, name: string): Promise<void> {
	await page.getByRole('combobox', { name: `Table or namespace ${nth}` }).click();
	await page.getByLabel(`Table or namespace ${nth}: search`).fill(name);
	await page
		.getByRole('option', { name: new RegExp(`^Use .*${name.replaceAll('$', '\\$')}$`) })
		.click();
}

test('a person gives an account a permit from My permits, and gets the header its program sends', async ({
	context,
	page,
}, testInfo) => {
	const token = `${TOKEN.member}:${testInfo.testId}`;
	await context.grantPermissions(['clipboard-read', 'clipboard-write']);
	await open({ context, page }, token, '/', {
		[`POST ${DOOR}`]: { status: 201, body: permit() },
	});
	await page.getByRole('button', { name: 'Account' }).click();
	await page.getByRole('menuitem', { name: 'My permits' }).click();
	await expect(page.getByRole('heading', { level: 1, name: 'My permits' })).toBeVisible();
	await page.getByRole('button', { name: 'Give a permit' }).click();

	const form = page.getByRole('dialog');
	const give = form.getByRole('button', { name: 'Give permit' });
	await expect(give).toBeDisabled();
	await pasteSubject(page, form, 'Machine account', REPORTER, 'reporter');
	await nameObject(page, 1, 'acme-wh$raw$orders');
	await form.getByLabel('What it may do with 1').click();
	await page.getByRole('option', { name: 'Read, add and replace rows' }).click();
	await form.getByRole('button', { name: 'Add another' }).click();
	await nameObject(page, 2, 'acme-wh$curated');
	await expect(form).toContainText(
		'reporter may read and write acme-wh › raw › orders, and read everything in acme-wh › curated, for 1 hour.',
	);
	await seed(page, token, { [`GET ${DOOR}`]: listed(permit()) });
	await give.click();

	const header = `x-lance-permit: ${ID}`;
	await expect(form).toContainText(header);
	await form.getByRole('button', { name: 'Copy header' }).click();
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(header);
	await form.getByRole('button', { name: 'Done' }).click();
	await expect(page.getByRole('list', { name: 'Active permits' })).toContainText(
		'reporter may read and write acme-wh › raw › orders, until',
	);

	const [asked] = (await postsTo(page, token, DOOR)) as { ends_at: string }[];
	expect(asked).toMatchObject({
		account: REPORTER,
		objects: [
			{ kind: 'table', id: 'acme-wh$raw$orders', rung: 'writer' },
			{ kind: 'namespace', id: 'acme-wh$curated', rung: 'reader' },
		],
	});
	const lasts = Date.parse(asked!.ends_at) - Date.now();
	expect(Math.abs(lasts - 3_600_000)).toBeLessThan(60_000);
});

test('what the catalog refuses stands at the field it is about', async ({
	context,
	page,
}, testInfo) => {
	const token = `${TOKEN.member}:${testInfo.testId}`;
	await open({ context, page }, token, '/permits', {});
	await page.getByRole('button', { name: 'Give a permit' }).click();
	const form = page.getByRole('dialog');
	const account = form.getByRole('combobox', { name: 'Machine account' });
	const orders = form.getByRole('combobox', { name: 'Table or namespace 1' });
	const give = form.getByRole('button', { name: /^(Give permit|Try again)$/ });
	await pasteSubject(page, form, 'Machine account', REPORTER, 'reporter');
	await nameObject(page, 1, 'acme-wh$raw$orders');

	const refused = async (status: number, detail: string, members = {}): Promise<void> => {
		await seed(page, token, { [`POST ${DOOR}`]: { status, body: { detail, ...members } } });
		await give.click();
	};
	await refused(403, 'refused', {
		permit_refusal: 'not_held',
		permit_field: 'objects',
		permit_object: 0,
	});
	await expect(orders).toHaveAccessibleDescription(/You may not do this here yourself/);
	await expect(account).not.toHaveAccessibleDescription(/You may not/);

	await refused(400, 'refused', {
		permit_refusal: 'not_a_machine_account',
		permit_field: 'account',
	});
	await expect(account).toHaveAccessibleDescription(/not the key of a machine account/);
	await expect(orders).not.toHaveAccessibleDescription(/You may not/);

	await refused(503, 'down');
	await expect(form.getByRole('alert')).toContainText('Not confirmed: ');
});

test('a person ends a permit, and the list says who ended it', async ({
	context,
	page,
}, testInfo) => {
	const token = `${TOKEN.member}:${testInfo.testId}`;
	const old = permit({ id: 'old', state: 'expired', ends_at: hoursFromNow(-30) });
	const mine = { person: 'bob' };
	await open({ context, page }, token, '/permits', {
		[`GET ${DOOR}`]: listed(permit(mine), old),
		[`POST ${DOOR}/${ID}/end`]: permit({ ...mine, ...ended('person', 'bob') }),
	});
	const past = page.getByRole('list', { name: 'Past permits' });
	await expect(past.getByTestId('permit-row')).toHaveCount(1);
	await page.getByRole('button', { name: 'End the permit of reporter' }).click();
	const ask = page.getByRole('alertdialog');
	await expect(ask).toContainText('What it wrote stays');
	await seed(page, token, {
		[`GET ${DOOR}`]: listed(permit({ ...mine, ...ended('person', 'bob') }), old),
	});
	await ask.getByRole('button', { name: 'End permit' }).click();
	await expect(past.getByTestId('permit-row').first()).toContainText('You ended it');
	await expect(page.getByText('No agent may act for you now.')).toBeVisible();
	expect((await calls(page, token)).map(({ path }) => path)).toContain(`${DOOR}/${ID}/end`);
});

test('who administers a project reads and ends the permits that reach into it, and nobody else is told of them', async ({
	context,
	page,
}, testInfo) => {
	const token = `${TOKEN.admin}:${testInfo.testId}`;
	await open({ context, page }, token, '/projects/acme/access', {
		'GET /management/v1/me': ME_ADMIN,
		'POST /management/v1/principals/names': {
			names: [{ key: 'dex~carol', display_name: 'Carol', email: null }],
			complete: true,
		},
		[`GET ${DOOR}?limit=100&project=acme`]: listed(
			permit({ person: 'dex~carol', objects_not_shown: 2 }),
		),
		[`POST ${DOOR}/${ID}/end`]: permit({
			person: 'dex~carol',
			...ended('administrator', 'alice'),
		}),
	});
	const permits = page.getByTestId('project-permits');
	await expect(permits.getByTestId('permit-row')).toContainText(
		'reporter, for Carol, may read and write acme-wh › raw › orders, and reach 2 objects in projects you do not manage, until',
	);
	await permits.getByRole('button', { name: 'End the permit of reporter' }).click();
	const ask = page.getByRole('alertdialog');
	await expect(ask).toContainText('The whole permit ends, also for 2 objects in other projects.');
	await ask.getByRole('button', { name: 'End permit' }).click();
	await expect(permits).toContainText('reporter can no longer use this permit.');

	const other = `${TOKEN.member}:${testInfo.testId}`;
	await context.clearCookies();
	await open({ context, page }, other, '/projects/acme/access', {});
	await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
	await expect(page.getByTestId('access-grants')).toBeVisible();
	await expect(permits).toHaveCount(0);
});
