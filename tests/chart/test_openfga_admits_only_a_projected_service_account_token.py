"""OpenFGA admits only the ServiceAccounts of the chart's own FGA clients, each by a token projected for its audience.

A caller it did not authenticate could write itself the estate's admin or replace the model. OpenFGA fetches the token
keys from the issuer mirror, since the cluster's own issuer refuses a fetch with no credential.
"""

import json
import subprocess
from pathlib import PurePosixPath

import pytest

from catalog.services.declaration import Declaration
from tests.chart.chart_render import DEFAULT_ARGS, containers, env_of, render, render_text


def _openfga(docs: tuple[dict, ...]) -> dict[str, str]:
    return next(env_of(c) for workload, name, c in containers(docs) if workload == "Deployment/sjobod-openfga" and name == "openfga")


def test_openfga_runs_oidc_against_the_mirrored_cluster_issuer_with_no_playground() -> None:
    docs = render(*DEFAULT_ARGS, "--set-string", "observability.logLevel=ERROR")
    server = _openfga(docs)
    host, port = server.get("OPENFGA_AUTHN_OIDC_ISSUER", "").removeprefix("http://").partition(":")[::2]
    mirror_service = next((d for d in docs if d.get("kind") == "Service" and d["metadata"]["name"] == host), None)
    mirror = next((env_of(c) for workload, _, c in containers(docs) if workload == f"Deployment/{host}"), {})

    assert {k: server.get(k) for k in ("OPENFGA_AUTHN_METHOD", "OPENFGA_AUTHN_OIDC_AUDIENCE", "OPENFGA_PLAYGROUND_ENABLED")} == {
        "OPENFGA_AUTHN_METHOD": "oidc",
        "OPENFGA_AUTHN_OIDC_AUDIENCE": "sjobod-openfga",
        "OPENFGA_PLAYGROUND_ENABLED": "false",
    }
    assert mirror_service is not None and [p["port"] for p in mirror_service["spec"]["ports"]] == [int(port)], f"no Service {host}:{port} for OpenFGA's issuer"
    assert mirror.get("SJOBOD_ISSUER_MIRROR_ISSUER") == server.get("OPENFGA_AUTHN_OIDC_ISSUER_ALIASES") == "https://kubernetes.default.svc.cluster.local"
    assert mirror.get("SJOBOD_LOG_LEVEL") == "ERROR", "the mirror logs at a level the release does not name"
    assert server.get("OPENFGA_HTTP_CORS_ALLOWED_ORIGINS", "*") != "*"


#: The accounts that write to OpenFGA: the catalog, and the hook that publishes the model.
_WRITERS = {"catalog", "hooks"}


def _projected(pod: dict, container: dict, path: str) -> set[tuple[str | None, str]]:
    """The (audience, file) of the projected ServiceAccount token mounted where `path` lives."""
    token = PurePosixPath(path)
    mount = next((m for m in container.get("volumeMounts") or [] if PurePosixPath(m["mountPath"]) == token.parent), None)
    volume = next((v for v in pod.get("volumes") or [] if mount and v["name"] == mount["name"]), {})
    return {
        (s["serviceAccountToken"].get("audience"), s["serviceAccountToken"]["path"])
        for s in volume.get("projected", {}).get("sources", [])
        if "serviceAccountToken" in s
    }


def test_only_a_tuple_writer_holds_an_openfga_token_and_no_governed_service_decides_without_one() -> None:
    docs = render(*DEFAULT_ARGS, "--set", "networkPolicy.enabled=true")
    audience = _openfga(docs)["OPENFGA_AUTHN_OIDC_AUDIENCE"]
    pods = {f"{d['kind']}/{d['metadata']['name']}": d["spec"]["template"]["spec"] for d in docs if d.get("kind") in {"Deployment", "Job"}}
    subjects_ref = next(
        e["valueFrom"]["configMapKeyRef"]
        for workload, name, c in containers(docs)
        if workload == "Deployment/sjobod-openfga" and name == "openfga"
        for e in c.get("env") or []
        if e["name"] == "OPENFGA_AUTHN_OIDC_SUBJECTS"
    )
    config_map = next(d for d in docs if d.get("kind") == "ConfigMap" and d["metadata"]["name"] == subjects_ref["name"])
    admitted = set(config_map["data"][subjects_ref["key"]].split(","))
    # OpenFGA reads its subjects once, at start; naming its clients on the pod template restarts it when they change.
    server_pod = next(d for d in docs if d.get("kind") == "Deployment" and d["metadata"]["name"] == "sjobod-openfga")["spec"]["template"]
    named = (server_pod["metadata"].get("annotations") or {}).get("sjobod.dev/openfga-clients", "")
    writers = {f"system:serviceaccount:default:sjobod-sa-{w}" for w in _WRITERS}
    declared = Declaration.model_validate_json(
        next(d for d in docs if d.get("kind") == "ConfigMap" and d["metadata"]["name"] == "sjobod-catalog-declaration")["data"]["declaration.json"]
    )
    seeded: dict[str, list[str]] = {}
    for role in declared.roles:
        seeded.setdefault(role.principal, []).append(role.relation)
    reaching = next(d for d in docs if d.get("kind") == "NetworkPolicy" and d["metadata"]["name"] == "sjobod-openfga")["spec"]["ingress"][0]["from"]
    reachers = {v for peer in reaching for e in peer["podSelector"]["matchExpressions"] for v in e["values"]}

    openfga_clients, wrong = set(), []
    for workload, name, container in containers(docs):
        env, pod = env_of(container), pods.get(workload, {})
        account = f"system:serviceaccount:default:{pod.get('serviceAccountName')}"
        if {"SJOBOD_FGA_API_URL", "FGA_API_URL"} & env.keys():
            openfga_clients.add(account)
            if _projected(pod, container, env.get("SJOBOD_FGA_TOKEN_FILE", "/unset")) != {(audience, "token")}:
                wrong.append(f"{workload}/{name}: no projected {audience!r} token at SJOBOD_FGA_TOKEN_FILE")
        elif env.get("SJOBOD_FGA_ENABLED") == "true":
            wrong.append(f"{workload}/{name}: turns authorization on with no OpenFGA address to decide at")
        if (
            any(
                s.get("audience") == audience
                for v in pod.get("volumes") or []
                for s in (v.get("projected") or {}).get("sources", [])
                for s in [s.get("serviceAccountToken") or {}]
            )
            and account not in writers
        ):
            wrong.append(f"{workload}/{name}: projects a {audience!r} token, and {account} writes no tuple")

    assert wrong == [], wrong
    assert admitted == openfga_clients == writers == {f"system:serviceaccount:default:sjobod-sa-{c}" for c in named.split(",")}, (
        f"OpenFGA admits {sorted(admitted)}; its clients are {sorted(openfga_clients)}; the writers are {sorted(writers)}; its pod names {named!r}"
    )
    deciding = {subject for subject, roles in seeded.items() if "decider" in roles}
    # A client that decides through the catalog is granted that role at the catalog's doors, as its own identity.
    assert deciding == set(), f"the declaration grants decision roles to {sorted(deciding)}"
    # Maintenance reclaims the trash and reports drift, both through the catalog.
    assert {subject: roles for subject, roles in seeded.items() if subject not in deciding} == {
        "kubernetes~system:serviceaccount:default:sjobod-sa-maintenance": ["reclaimer", "reconciler"]
    }, seeded
    assert reachers == {"catalog", "catalog-rows", "openfga-model"}, f"OpenFGA's API is reachable from {sorted(reachers)}"


@pytest.mark.parametrize(
    ("values", "refusal"),
    [
        pytest.param(
            ("--set-string", "openfga.serviceAccount.name=other-openfga"),
            'openfga.serviceAccount must be create=false, name="sjobod-openfga"',
            id="another-account",
        ),
        pytest.param(
            ("--set", "openfga.serviceAccount.create=true"),
            'openfga.serviceAccount must be create=false, name="sjobod-openfga"',
            id="the-subcharts-own-account",
        ),
        pytest.param(
            ("--set-string", r"openfga.podAnnotations.sjobod\.dev/openfga-account=another"),
            'openfga.podAnnotations.sjobod.dev/openfga-account is "another", but OpenFGA runs as "sjobod-openfga"',
            id="a-pod-template-naming-another-account",
        ),
        pytest.param(
            ("--set-json", 'openfga.extraVolumes=[{"name":"openfga-config","secret":{"secretName":"other-infra-credentials"}}]'),
            'mounts the Secret "other-infra-credentials" as openfga-config, but this release renders the datastore credentials as "sjobod-infra-credentials"',
            id="another-releases-credentials",
        ),
    ],
)
def test_a_name_the_subchart_cannot_template_is_refused_unless_it_is_this_releases(values: tuple[str, ...], refusal: str) -> None:
    """A subchart's values cannot template, so the account OpenFGA runs as and the Secret holding its database address are
    written out with the release's name, and one that names anything else would start OpenFGA under a wrong account or
    with no database."""
    with pytest.raises(subprocess.CalledProcessError) as refused:
        render_text(*DEFAULT_ARGS, *values)

    assert refusal in refused.value.stderr


def _openfga_env(**settings: str) -> tuple[str, str]:
    """The render flag that gives OpenFGA the chart's own environment with `settings` over it, since a list is replaced whole."""
    values = {
        "OPENFGA_AUTHN_OIDC_ISSUER_ALIASES": "https://kubernetes.default.svc.cluster.local",
        "OPENFGA_LIST_OBJECTS_DEADLINE": "3s",
        "OPENFGA_LIST_USERS_DEADLINE": "3s",
        **settings,
    }
    subjects = {"name": "OPENFGA_AUTHN_OIDC_SUBJECTS", "valueFrom": {"configMapKeyRef": {"name": "sjobod-openfga-authn", "key": "subjects"}}}
    return "--set-json", f"openfga.extraEnvVars={json.dumps([subjects, *({'name': name, 'value': value} for name, value in values.items())])}"


@pytest.mark.parametrize(
    ("values", "refusal"),
    [
        pytest.param(
            ("--set-string", "auth.fgaListDeadline=5s"),
            'OpenFGA\'s OPENFGA_LIST_OBJECTS_DEADLINE is "3s", but the catalog trusts a list answered before "5s"',
            id="a-list-objects-deadline-other-than-the-catalogs",
        ),
        pytest.param(
            _openfga_env(OPENFGA_LIST_USERS_DEADLINE="5s"),
            'OpenFGA\'s OPENFGA_LIST_USERS_DEADLINE is "5s", but the catalog trusts a list answered before "3s"',
            id="a-list-users-deadline-other-than-the-catalogs",
        ),
        pytest.param(
            ("--set-string", "openfga.requestTimeout=2s"), 'OpenFGA\'s request timeout is "2s", but its list deadline is "3s"', id="a-shorter-request-timeout"
        ),
        pytest.param(
            ("--set-string", "openfga.requestTimeout=5s", *_openfga_env(OPENFGA_REQUEST_TIMEOUT="2s")),
            'OpenFGA\'s request timeout is "2s", but its list deadline is "3s"',
            id="a-shorter-request-timeout-in-the-environment-which-wins",
        ),
        pytest.param(
            ("--set-string", "auth.fgaListDeadline=5s", *_openfga_env(OPENFGA_LIST_OBJECTS_DEADLINE="5s", OPENFGA_LIST_USERS_DEADLINE="5s")),
            'OpenFGA\'s request timeout is "3s", but its list deadline is "5s"',
            id="a-list-deadline-past-the-servers-default-request-timeout",
        ),
        pytest.param(
            ("--set", "openfga.listObjectsMaxResults=999"), 'OpenFGA\'s OPENFGA_LIST_OBJECTS_MAX_RESULTS is "999"', id="a-list-objects-cap-below-the-catalogs"
        ),
        pytest.param(
            _openfga_env(OPENFGA_LIST_USERS_MAX_RESULTS="999"),
            'OpenFGA\'s OPENFGA_LIST_USERS_MAX_RESULTS is "999"',
            id="a-list-users-cap-below-the-catalogs-in-the-environment",
        ),
        pytest.param(
            _openfga_env(OPENFGA_LISTOBJECTSMAXRESULTS="10"),
            "openfga.extraEnvVars sets OPENFGA_LISTOBJECTSMAXRESULTS, which OpenFGA reads before OPENFGA_LIST_OBJECTS_MAX_RESULTS",
            id="the-spelling-that-overrides-the-one-judged",
        ),
    ],
)
def test_a_setting_under_which_openfga_would_cut_a_list_unseen_is_refused(values: tuple[str, ...], refusal: str) -> None:
    """OpenFGA answers a list it cut as a success, and the catalog takes one for whole when it came back before the list
    deadline with fewer than 1,000 entries."""
    with pytest.raises(subprocess.CalledProcessError) as refused:
        render_text(*DEFAULT_ARGS, *values)

    assert refusal in refused.value.stderr


def test_only_openfgas_readiness_asks_its_database() -> None:
    """OpenFGA's gRPC health service and its `/healthz` both ping the database, so a liveness probe on either restarts
    OpenFGA for as long as the database is away."""
    (server,) = [c for workload, name, c in containers(render(*DEFAULT_ARGS)) if workload == "Deployment/sjobod-openfga" and name == "openfga"]
    ports = {port["name"]: port["containerPort"] for port in server["ports"]}

    assert server["readinessProbe"]["grpc"] == {"port": ports["grpc"]}
    assert "grpc" not in server["livenessProbe"]
    assert server["livenessProbe"]["httpGet"] == {"path": "/metrics", "port": "metrics"}
    assert env_of(server)["OPENFGA_METRICS_ADDR"] == f"0.0.0.0:{ports['metrics']}"
