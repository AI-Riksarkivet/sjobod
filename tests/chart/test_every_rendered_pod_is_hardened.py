"""Every pod the product chart and the operator's chart render, a subchart's and a hook's among them, meets the Pod Security
Standards' `restricted` level on a read-only root filesystem. Every container of a development fixture runs under the same
hardened security context, and a fixture's scratch volumes are bounded.
"""

from collections.abc import Callable
from typing import Final

import pytest

from tests.chart.chart_render import DEFAULT_ARGS, PROD_ARGS, pod_template, render, render_fixture, render_operator


#: Each key of the baseline with the value it must hold; a weaker value counts as missing.
HOLDS: Final[frozendict[str, Callable[[object], bool]]] = frozendict(
    {
        "runAsNonRoot": lambda value: value is True,
        "seccompProfile": lambda value: isinstance(value, dict) and value.get("type") in ("RuntimeDefault", "Localhost"),
        "allowPrivilegeEscalation": lambda value: value is False,
        "readOnlyRootFilesystem": lambda value: value is True,
        "capabilities": lambda value: isinstance(value, dict) and "ALL" in (value.get("drop") or []) and not value.get("add"),
    }
)
BASELINE = tuple(HOLDS)

#: The baseline keys Kubernetes also takes on the pod, whose containers inherit them. The others exist on a container only.
POD_INHERITABLE = ("runAsNonRoot", "seccompProfile")

#: The other security context keys a pod may set. Any further one (`privileged`, `procMount`, `seLinuxOptions`, `sysctls`)
#: is a key `restricted` refuses or limits.
IDENTITY_KEYS = frozenset({"runAsUser", "runAsGroup", "fsGroup", "fsGroupChangePolicy", "supplementalGroups"})

#: The volume types `restricted` admits.
ADMITTED_VOLUMES = frozenset({"configMap", "csi", "downwardAPI", "emptyDir", "ephemeral", "persistentVolumeClaim", "projected", "secret"})

HOST_NAMESPACES = ("hostNetwork", "hostPID", "hostIPC")

SLOTS = ("containers", "initContainers")

#: The development fixtures whose charts are this repository's own.
FIXTURES = ("dex", "observability", "openbao", "postgres", "registry", "rustfs")


def _pods(docs: tuple[dict, ...]) -> list[tuple[str, dict]]:
    """(`Kind/name`, podSpec) for every pod these documents run, a bare `Pod` included."""
    found = [(doc, doc if doc.get("kind") == "Pod" else pod_template(doc)) for doc in docs]
    return [(f"{doc['kind']}/{doc['metadata']['name']}", pod["spec"]) for doc, pod in found if pod is not None]


def _containers(pod: dict) -> list[dict]:
    return [container for slot in SLOTS for container in pod.get(slot) or []]


def _missing(pod: dict, container: dict) -> list[str]:
    """The baseline keys this container holds neither itself nor, where the pod can set one, through its pod."""
    pod_context = pod.get("securityContext") or {}
    effective = {key: pod_context[key] for key in POD_INHERITABLE if key in pod_context} | (container.get("securityContext") or {})
    return [key for key in BASELINE if not (key in effective and HOLDS[key](effective[key]))]


def _refused_context(holder: dict) -> list[str]:
    """What this pod's or container's own security context sets that `restricted` refuses."""
    context = holder.get("securityContext") or {}
    root = ["runAsUser: 0"] if context.get("runAsUser") == 0 else []
    return root + sorted(context.keys() - IDENTITY_KEYS - HOLDS.keys())


def _breaches(pod: dict) -> dict[str, list[str]]:
    """Each part of the pod that breaks `restricted` or the read-only root filesystem, with what it breaks."""
    volumes = [f"volume {volume['name']}" for volume in pod.get("volumes") or [] if not volume.keys() - {"name"} <= ADMITTED_VOLUMES]
    parts = {"pod": [name for name in HOST_NAMESPACES if pod.get(name)] + volumes + _refused_context(pod)}
    for container in _containers(pod):
        host_ports = ["hostPort" for port in container.get("ports") or [] if port.get("hostPort")]
        parts[container["name"]] = _missing(pod, container) + _refused_context(container) + host_ports
    return {part: broken for part, broken in parts.items() if broken}


@pytest.mark.parametrize(
    "rendered",
    [
        pytest.param(lambda: render(*DEFAULT_ARGS), id="development"),
        pytest.param(lambda: render(*PROD_ARGS), id="production"),
        pytest.param(render_operator, id="operator"),
    ],
)
def test_every_pod_of_a_product_chart_meets_restricted(rendered: Callable[[], tuple[dict, ...]]) -> None:
    pods = _pods(rendered())
    assert pods, "the chart renders no pod"

    refused = {name: broken for name, pod in pods if (broken := _breaches(pod))}
    assert not refused, f"pods `restricted` refuses, or with a writable root filesystem: {refused}"


@pytest.mark.parametrize("fixture", FIXTURES)
def test_every_container_of_a_development_fixture_holds_the_baseline(fixture: str) -> None:
    pods = _pods(render_fixture(fixture, own_templates=True))
    assert pods, f"{fixture} renders no workload"

    unhardened = {f"{name}/{c['name']}": missing for name, pod in pods for c in _containers(pod) if (missing := _missing(pod, c))}
    assert not unhardened, f"containers of {fixture} without the baseline: {unhardened}"


@pytest.mark.parametrize("fixture", FIXTURES)
def test_every_scratch_volume_of_a_development_fixture_has_a_size_limit(fixture: str) -> None:
    """A full scratch volume without a limit fills the node's disk, and the kubelet evicts other pods for it."""
    pods = _pods(render_fixture(fixture, own_templates=True))
    assert pods, f"{fixture} renders no workload"

    unbounded = [
        f"{name}/{v['name']}" for name, pod in pods for v in pod.get("volumes") or [] if "emptyDir" in v and not (v["emptyDir"] or {}).get("sizeLimit")
    ]
    assert not unbounded, f"scratch volumes of {fixture} without a size limit: {unbounded}"
