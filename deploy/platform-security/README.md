# Sjöbod under Kyverno, Cilium and Tetragon

What a platform's policy tools must be told about Sjöbod, as files to copy
([the operators' guide](../../docs/OPERATORS.md#11--admission-policies-network-policies-and-a-runtime-monitor) says why).

## For a platform team

Each file says `default` where your namespace goes.

| File | What it is |
| --- | --- |
| `sjobod-network.yaml` | Values for the Sjöbod chart: network policies on, with the platform's services named by selector |
| `cilium-apiserver.yaml` | Cilium: lets the pods that call the Kubernetes API reach it |
| `kyverno-policies.yaml` | Values for Kyverno's own `kyverno-policies` chart: the `restricted` level, in Sjöbod's namespace |
| `kyverno-images.yaml` | Kyverno: an image under Sjöbod's name runs only when Sjöbod's release workflow signed it |
| `tetragon-programs.yaml` | Tetragon: reports each program started in Sjöbod's pods, and stops none. Without Tetragon's runtime hooks it misses a container's first programs |

In `sjobod-network.yaml`, replace `API_SERVER_IP` with the address of your API server, one `ipBlock` for each. In
`cilium-apiserver.yaml` and there, 6443 is the port it listens on. The file names only the telemetry gateway: where the
platform's other services are external too (`deploy/values-prod.yaml`), also set `postgres.egress`, `objectStore.egress`,
`openbao.egress`, `nats.egress`, `auth.oidc.egress` and `auth.fgaEgress`. The chart refuses to render without them, and says
which one is missing.

## For whoever works on the lane

`.github/workflows/platform-security.yml` runs `scripts/platform_security_lane.sh` once a week and by hand
(`gh workflow run platform-security.yml`): a kind cluster with the three tools and the files above, the development
install with a choice of its live tests, then `scripts/platform_security_checks.sh`. `lane/` holds what only that cluster
needs. It runs on a GitHub runner alone, because Tetragon and Cilium change the kernel of the computer they run on.

A check ends as PASS, FAIL or NOT PROVEN, with its evidence. Any FAIL turns the run red. The logs, the recorded programs
and every dropped connection of the run are in its artifact, `platform-security`.
