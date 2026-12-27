# chart/templates/openfga-migrate.yaml

## `name: {{ include "lance.fullname" . }}-openfga-migrate-{{ $spec | sha256sum | trunc 8 }}`

The name carries a digest of the Job's own rendered spec. An upgrade that changes nothing in it leaves the finished Job in
place and runs nothing; one that changes the image, the database's address or an argument creates the next Job. Give it no TTL and
no hook annotation: a Job removed by a TTL is created again by the next upgrade, and a hook runs on every sync.

Any edit inside `lance.openfgaMigrateSpec` changes the digest, a comment included, and so runs the migration again.

## `securityContext: { fsGroup: 65532 }`

The OpenFGA image runs as uid 65532 and the mounted Secret belongs to root. Without the group `openfga migrate` cannot read
its config file, ignores that error (`cmd/root.go`, v1.23.1) and runs with an empty database address.

## `until nc -z -w 5 …`

On k3s from 1.34.13, 1.35.10, 1.36.6 and 1.37.2 on, a connection to a Service without a running pod gets no answer, where it
was refused at once before (k3s-io/k3s#15115). Without the limit one try waits two minutes, also when Postgres is up long
before.

## `- { name: openfga-config, mountPath: /etc/openfga, readOnly: true }`

The database address holds the Postgres password, so it comes as a file. OpenFGA reads `datastore.uri` from
`/etc/openfga/config.yaml`.

## `- { name: HOME, value: /tmp }`

The root filesystem is read-only and the CLI writes under `$HOME`.
