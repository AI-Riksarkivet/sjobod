import { principalKey } from '#lib/access/principal.ts';
import { roleIdOf, type ProjectRole } from '#lib/remote/people.api.ts';
import { principalLabel } from '#lib/remote/principal-names.svelte.ts';

/** The name a person, an account or a nested role is shown and listed by among a role's people. Reactive, since a name can
 *  come after the list. `roles` is every role of the project. */
export function holderName(user: string, roles: readonly ProjectRole[]): string {
	const nested = roleIdOf(user);
	return nested === null
		? principalLabel(principalKey(user)).text
		: `role ${roles.find((r) => r.id === nested)?.name ?? nested}`;
}
