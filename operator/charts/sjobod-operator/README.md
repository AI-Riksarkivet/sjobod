# sjobod-operator

The Sjöbod operator makes the lakehouse's catalog hold the projects, warehouses, roles, grants and locks that a cluster
declares as resources (`sjobod.dev/v1alpha1`). Install `sjobod-operator-crds` first. `values.yaml` describes every value, and
[OPERATORS.md](../../../docs/OPERATORS.md) has the procedure and the samples.

## Which namespace may declare what

| Value | What it lists |
|---|---|
| `watchNamespaces` | The projects and warehouses each namespace may declare. The release's own may declare any, unless it is listed |
| `lockNamespaces` | The projects each namespace may declare locks of (`LakehouseLock`). Empty by default, and no namespace is exempt |

Delete a resource before its id or its namespace leaves a list. Afterwards its deletion ends nothing in the catalog: what it declared
stays, and stays git's, until a listed namespace declares it again.

## Locks in git

```yaml
lockNamespaces:
  lakehouse-locks: ["research"]
```

The lakehouse chart must also set `operator.declaresLocks: true`. Without it a lock reports `OperatorRoleMissing`.

**Whoever can change a `LakehouseLock` can let themselves past the lock.** Give locks a namespace that only the tool applying
them can write to, and let a lock manager or the security owner review each change to the files. A project's `expectsLocks`
is only added to from a namespace that `lockNamespaces` does not list for the project: a name taken off there stays, and the
project is not `Ready`. Deleting a `LakehouseLock`, or this release, unlocks nothing. The rest is in OPERATORS.md § 12,
*Locks in git*.
