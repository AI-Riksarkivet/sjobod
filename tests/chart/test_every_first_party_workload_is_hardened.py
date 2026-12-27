"""Every container the chart's own templates render, in a Job or an init container too, runs under the hardened security
context `lance.securityContext` writes, and so does every container of a development fixture, whose scratch volumes are
bounded too. A subchart's workloads are left out.
"""

import re
from collections.abc import Callable
from typing import Final

import pytest
import yaml
from test_invariants import _helm_template

from tests.chart.chart_render import render_fixture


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

#: Where Helm's `# Source:` header places a subchart's documents.
_SUBCHART_SOURCE = "sjobod/charts/"

WORKLOAD_KINDS = ("Deployment", "StatefulSet", "DaemonSet", "Job", "CronJob")

SLOTS = ("containers", "initContainers")

#: The development fixtures whose charts are this repository's own.
FIXTURES = ("dex", "observability", "openbao", "postgres", "registry", "rustfs")


def _effective(pod: dict, container: dict) -> dict[str, object]:
    """The security context in force on this container: its own value, else the pod's where the pod can set one."""
    pod_context = pod.get("securityContext") or {}
    inherited = {key: pod_context[key] for key in POD_INHERITABLE if key in pod_context}
    return inherited | (container.get("securityContext") or {})


def _first_party_workloads() -> list[tuple[str, str, dict]]:
    """(kind, name, podSpec) for every workload this chart's own templates render."""
    rendered = _helm_template()
    out: list[tuple[str, str, dict]] = []
    for chunk in rendered.split("\n---\n"):
        source = re.search(r"^# Source: (\S+)", chunk, re.MULTILINE)
        if not source or _SUBCHART_SOURCE in source.group(1):
            continue
        try:
            doc = yaml.safe_load(chunk)
        except yaml.YAMLError:
            continue
        if not isinstance(doc, dict) or doc.get("kind") not in WORKLOAD_KINDS:
            continue
        out.append((doc["kind"], doc["metadata"]["name"], _pod_spec(doc)))
    return out


def _pod_spec(workload: dict) -> dict:
    spec = workload.get("spec") or {}
    template = (spec.get("jobTemplate") or {}).get("spec", {}).get("template") if workload["kind"] == "CronJob" else spec.get("template")
    return (template or {}).get("spec") or {}


def _fixture_pods(fixture: str) -> list[tuple[str, dict]]:
    """(`Kind/name`, podSpec) for every workload the fixture's own templates render."""
    docs = render_fixture(fixture, own_templates=True)
    return [(f"{doc['kind']}/{doc['metadata']['name']}", _pod_spec(doc)) for doc in docs if doc.get("kind") in WORKLOAD_KINDS]


def _missing(pod: dict, container: dict) -> list[str]:
    """The baseline keys this container does not hold."""
    effective = _effective(pod, container)
    return [key for key in BASELINE if not (key in effective and HOLDS[key](effective[key]))]


#: The baseline keys a container may lack, by `Kind/workload/container` and slot. A container is listed only for what its
#: image cannot run under, so the list shrinks and never grows.
_UNHARDENED_TODAY: Final[frozendict[str, dict[str, tuple[str, ...]]]] = frozendict(
    {
        # Run as any uid but root, the nats CLI of nats-box 0.20.2 fails with `could not load schema`.
        "Job/nats-stream/nats": {"containers": ("runAsNonRoot",)},
        "Job/nats-stream-retire/nats": {"containers": ("runAsNonRoot",)},
    }
)


def _key(kind: str, name: str, container: str) -> str:
    """`Kind/workload/container`, without the release prefix and the revision suffix."""
    name = name.removeprefix("sjobod-")
    return f"{kind}/{re.sub(r'-r\d+$', '', name)}/{container}"


@pytest.mark.parametrize("slot", SLOTS)
def test_no_new_first_party_container_renders_without_the_baseline(slot: str) -> None:
    tag = "init" if slot == "initContainers" else "containers"
    unexpected: dict[str, list[str]] = {}
    for kind, name, pod in _first_party_workloads():
        for container in pod.get(slot) or []:
            missing = _missing(pod, container)
            if not missing:
                continue
            key = _key(kind, name, container["name"])
            allowed = _UNHARDENED_TODAY.get(key, {}).get(tag, ())
            surprising = [m for m in missing if m not in allowed]
            if surprising:
                unexpected[key] = surprising

    assert not unexpected, (
        f"NEW first-party {slot} rendering without the baseline: {unexpected}. "
        "Harden it, or argue for it by name in `_UNHARDENED_TODAY` — the list only shrinks."
    )


@pytest.mark.parametrize("fixture", FIXTURES)
def test_every_container_of_a_development_fixture_holds_the_baseline(fixture: str) -> None:
    pods = _fixture_pods(fixture)
    assert pods, f"{fixture} renders no workload"

    unhardened = {f"{name}/{c['name']}": missing for name, pod in pods for slot in SLOTS for c in pod.get(slot) or [] if (missing := _missing(pod, c))}
    assert not unhardened, f"containers of {fixture} without the baseline: {unhardened}"


@pytest.mark.parametrize("fixture", FIXTURES)
def test_every_scratch_volume_of_a_development_fixture_has_a_size_limit(fixture: str) -> None:
    """A full scratch volume without a limit fills the node's disk, and the kubelet evicts other pods for it."""
    pods = _fixture_pods(fixture)
    assert pods, f"{fixture} renders no workload"

    unbounded = [
        f"{name}/{v['name']}" for name, pod in pods for v in pod.get("volumes") or [] if "emptyDir" in v and not (v["emptyDir"] or {}).get("sizeLimit")
    ]
    assert not unbounded, f"scratch volumes of {fixture} without a size limit: {unbounded}"
