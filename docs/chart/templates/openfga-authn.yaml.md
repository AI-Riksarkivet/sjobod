# chart/templates/openfga-authn.yaml

The OpenFGA subchart takes several of Sjöbod's names as literals, because subchart values cannot be templates. This template
compares each with what the release renders and stops the render when they differ. It also renders the list of accounts
OpenFGA admits.

## `{{- $account := printf "%s-openfga" .Release.Name }}`

OpenFGA runs as the account `security-sa.yaml` renders for it, which mounts no API token. The subchart's own account mounts
one and is granted a Role to read Jobs.

A pod mounts its account's token when it starts, and a changed account alone changes no pod template. The pod annotation
`sjobod.dev/openfga-account` names the account, so a change replaces the pod.

## `{{- if ne $mounted $credentials }}`

Under any other Secret name OpenFGA would start with no database address and fail at runtime.

## `{{- if ne $named (include "lance.openfgaClients" .) }}`

OpenFGA reads its list of admitted accounts once, at start, and an edited ConfigMap restarts no pod. A running server would
keep admitting an account the chart no longer lists. The pod annotation `sjobod.dev/openfga-clients` names the list, so a
change replaces the pod. Turning `auth.enabled` on changes the list and not the annotation: nothing is admitted until the
OpenFGA pod restarts.

## `{{- if not $subjects }}{{- $subjects = "system:serviceaccount:-:no-fga-client" }}{{- end }}`

An empty list would admit every account in the cluster. With auth off the list names one that cannot exist, since a
namespace cannot be called `-`.

## `{{- range $variable := list "OPENFGA_LIST_OBJECTS_DEADLINE" "OPENFGA_LIST_USERS_DEADLINE" }}`

When a ListObjects or ListUsers call reaches its deadline, OpenFGA returns what it has found so far as a success
(v1.23.1). The catalog therefore trusts a list only when it came back sooner (ADR 0237), and all three must use the same
deadline.

## `{{- $ends := toString ($fga.requestTimeout | default "3s") }}`

OpenFGA's request timeout (3 s unless set) ends a list the same way, and OpenFGA boots with one up to 3 s shorter than the
list deadline. Equal is enough: both of its clocks start after the catalog's own, so a cut list comes back at the
deadline or later.

## `{{- range $variable, $set := dict "OPENFGA_LIST_OBJECTS_MAX_RESULTS"`

The catalog takes an answer of 1,000 for one that may be cut, and a shorter one for whole. A cap of 0, which is none, is
refused too: OpenFGA then drops the errors a list met and answers the rest.

## `{{- range $variable, $spelling := dict "OPENFGA_LIST_OBJECTS_DEADLINE"`

OpenFGA reads each setting under two names, and the one with no underscore inside the setting's name wins (measured on
v1.23.1). The checks read the other.

## `{{- if .Values.auth.serviceAccountIssuerPublic }}`

With a public issuer there is no mirror, so OpenFGA must fetch the keys from `auth.serviceAccountIssuer` itself. Otherwise
it fetches them from the mirror (`issuer-mirror.yaml`), and its issuer alias must equal the `iss` the tokens carry.
