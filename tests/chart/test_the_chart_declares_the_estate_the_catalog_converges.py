"""The estate declaration the chart renders is one the catalog's own model accepts.

One it refused would converge nothing on a deployed estate, and only the catalog's log would say so.
"""

import json
import subprocess
from typing import Any

import pytest

from catalog.services.declaration import Declaration, DeclaredEstateRole
from tests.chart.chart_render import DEFAULT_ARGS, render, render_text


def _declaration(*extra: str) -> Declaration:
    """The declaration the catalog would read off a release rendered with `extra`, found the way the pod finds it."""
    docs: tuple[dict[str, Any], ...] = render(*DEFAULT_ARGS, *extra)
    (catalog,) = [d for d in docs if d and d.get("kind") == "Deployment" and d["metadata"]["name"].endswith("-catalog")]
    spec = catalog["spec"]["template"]["spec"]
    (container,) = [c for c in spec["containers"] if c["name"] == "catalog"]
    path = next(e["value"] for e in container["env"] if e["name"] == "LANCE_DECLARATION_FILE")
    (mount,) = [m for m in container["volumeMounts"] if path.startswith(f"{m['mountPath']}/")]
    (volume,) = [v for v in spec["volumes"] if v["name"] == mount["name"]]
    (config,) = [d for d in docs if d and d.get("kind") == "ConfigMap" and d["metadata"]["name"] == volume["configMap"]["name"]]
    return Declaration.model_validate_json(config["data"][path.removeprefix(f"{mount['mountPath']}/")])


def _account(component: str) -> str:
    return f"kubernetes~system:serviceaccount:default:sjobod-sa-{component}"


def test_a_fresh_install_declares_the_bootstrap_admin_and_its_services_over_the_estate() -> None:
    """The declaration is the only source of the estate's first grants, and it names no project."""
    declared = _declaration("--set-string", "auth.bootstrapAdmin=dex~alice")

    assert declared == Declaration(
        admins=["dex~alice"],
        roles=[
            DeclaredEstateRole(relation=relation, principal=_account(component))
            for component, relation in (
                ("maintenance", "reclaimer"),
                ("maintenance", "reconciler"),
            )
        ],
    )


def test_the_accounts_that_act_only_under_a_permit_are_declared_beside_the_roles() -> None:
    """Both kinds of machine account reach the catalog as it spells them."""
    accounts = [
        "corp-client~agents",
        f"corp-client~{'é+ ' * 41}e",
        "kubernetes~system:serviceaccount:agents:runner",
        "kubernetes~system:serviceaccount:a-1:run.ner-2",
    ]

    assert _declaration("--set-json", f"auth.permitOnly={json.dumps(accounts)}").permit_only == accounts


@pytest.mark.parametrize(
    "named",
    [
        pytest.param("corp~alice", id="a-person"),
        pytest.param("agents", id="no-principal"),
        pytest.param("corp-client~", id="nobody"),
        pytest.param("-client~agents", id="a-client-of-no-issuer"),
        pytest.param("corp-client~agents ", id="a-space-at-the-end"),
        pytest.param("corp-client~\u00a0agents", id="a-no-break-space-at-the-start"),
        pytest.param("corp-client~age\u0085nts", id="a-control-character"),
        pytest.param(f"corp-client~{'a' * 496}", id="a-client-id-too-long"),
        pytest.param(f"corp-client~{'é' * 83}", id="a-client-id-too-long-once-encoded"),
        pytest.param("kubernetes~jobs:reporter", id="a-service-account-by-namespace-and-name"),
        pytest.param("kubernetes~system:serviceaccount:jobs", id="a-service-account-without-its-namespace"),
        pytest.param("kubernetes~system:serviceaccount:jobs:reporter ", id="a-service-account-and-a-space"),
        pytest.param("kubernetes~system:serviceaccount:Jobs:reporter", id="no-namespace-name"),
        pytest.param("kubernetes~system:serviceaccount:jobs:-reporter", id="no-service-account-name"),
        pytest.param(f"kubernetes~system:serviceaccount:{'j' * 64}:reporter", id="a-namespace-too-long"),
        pytest.param(f"kubernetes~system:serviceaccount:jobs:{'r' * 254}", id="a-service-account-name-too-long"),
    ],
)
def test_a_permit_only_account_that_no_machine_signs_in_as_fails_the_render(named: str) -> None:
    """The catalog would refuse the whole declaration, or hold an account nobody uses and leave the meant one its rights."""
    with pytest.raises(subprocess.CalledProcessError) as refused:
        render_text(*DEFAULT_ARGS, "--set-json", f"auth.permitOnly={json.dumps([named])}")

    assert f"auth.permitOnly names {named}, which is no machine account's principal" in refused.value.stderr


def test_the_operators_account_holds_each_estate_role_only_where_the_release_declares_it() -> None:
    """The operator is a release of its own and cannot grant itself authority over the catalog."""
    enabled = ("--set", "operator.enabled=true", "--set-string", "operator.serviceAccount.name=sjobod-operator")
    elsewhere = _declaration(*enabled, "--set-string", "operator.serviceAccount.namespace=sjobod-system")

    account = "kubernetes~system:serviceaccount:sjobod-system:sjobod-operator"
    assert {role.relation for role in elsewhere.roles if role.principal == account} == {"operator"}, "the right to declare locks is asked for apart"
    locking = _declaration(*enabled, "--set-string", "operator.serviceAccount.namespace=sjobod-system", "--set", "operator.declaresLocks=true")
    assert {role.relation for role in locking.roles if role.principal == account} == {"operator", "lock_operator"}
    assert [role for role in _declaration().roles if role.relation == "operator"] == []
