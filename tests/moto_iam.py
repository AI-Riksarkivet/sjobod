"""moto judging every request by its caller's IAM policy, for a claim about which identity reads or writes the store."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

import pytest
from moto import settings as moto_settings
from moto.core.authorization import ActionAuthenticatorMixin


@contextmanager
def iam_enforced() -> Generator[None]:
    """Enforce IAM on every moto server of this process during the block. Create the users and roles before entering it.

    Signatures are judged too. moto 5.2.7 answers `SignatureDoesNotMatch` to a Lance list under a prefix that holds a
    space, so a test here names none.

    `AssumeRoleWithWebIdentity` is let through unsigned, as on AWS, because moto 5.2.7 answers it 500. The session it
    issues is held to its role's policy.
    """
    gate = ActionAuthenticatorMixin._authenticate_and_authorize_normal_action  # noqa: SLF001 — moto publishes no seam for this

    def _as_aws_gates(self: Any, resource: str = "*") -> None:  # noqa: ANN401 — the moto response class the mixin is mixed into
        if self._get_action() != "AssumeRoleWithWebIdentity":
            gate(self, resource)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ActionAuthenticatorMixin, "_authenticate_and_authorize_normal_action", _as_aws_gates)
        patch.setattr(moto_settings, "INITIAL_NO_AUTH_ACTION_COUNT", 0)
        yield
