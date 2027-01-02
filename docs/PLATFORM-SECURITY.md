---
title: What the platform adds
description: "What a lock closes by itself, and what Cilium, Kyverno and Tetragon close around it, with the settings and how to see that they work."
---

# What the platform adds to a lock

Only the lakehouse knows that a table is [locked](LOCKS.md) and who is cleared. It decides that at every request, and needs none of
the tools on this page for it. They narrow what is left once rows or keys are outside the lakehouse.

The tools are the platform's: Cilium for the network, Kyverno for what may start, Tetragon for what runs. What each must be told
about Sjöbod in general is in [OPERATORS.md § 11](OPERATORS.md#11-admission-policies-network-policies-and-a-runtime-monitor), and
the files to copy are in
[`deploy/platform-security/`](https://github.com/AI-Riksarkivet/sjobod/tree/main/deploy/platform-security).

## Who closes what

**Checked weekly** means that `.github/workflows/platform-security.yml` tries the setting on a test cluster once a week, with the
development stand-ins for the platform's services. **Not checked** means that no run tries it yet: prove it on your own cluster.

| What could happen | Who closes it | Checked weekly |
| --- | --- | --- |
| Somebody not cleared asks for rows, or for a key to a locked table's files | the lakehouse | yes: the table's owner and the estate's administrator are refused rows, writes and keys, and only the named upkeep account gets a key |
| A key copied out of a job is used from somewhere else | [Cilium](#only-known-workloads-reach-the-store): only known workloads reach the store | for the development store: a named job is admitted, its neighbour in the same namespace is not |
| Somebody writes to OpenFGA past the catalog, and opens a lock | [Cilium](#only-the-catalog-reaches-openfga): only the catalog reaches it. The lakehouse mends the lock within five minutes and raises an alarm | the refusals, for the OpenFGA the chart runs. Not the mending or the alarm |
| A job that reads locked rows sends them out | [Cilium](#a-job-that-reads-locked-rows-sends-nothing-out): it reaches the catalog and the store alone. Kubernetes' Pod Security refuses a pod on the host's network, which Cilium's policy would not hold | yes, both, with the development store. Not with a store outside the cluster (`toFQDNs`) |
| A pod takes the store's administrator keys | [Kyverno](#only-the-store-uses-its-administrator-keys): only the store's own workloads start with them | yes, for the development store |
| A changed image runs under Sjöbod's name | [Kyverno's signature rule](OPERATORS.md#admission-kyverno) | an unsigned image is refused; that a released one is admitted is not proven yet |
| Another program runs in one of Sjöbod's pods | [Tetragon](OPERATORS.md#runtime-tetragon) reports it | yes |
| Another program runs in a job that reads locked rows | [Tetragon](#what-runs-beside-locked-rows) reports it, or stops it | that a program is reported. Not the files, nor that one is stopped |
| Somebody cleared passes on what they read | nobody. The audit trail shows which tables they read | |

## Only known workloads reach the store

**Why.** A key to a table's files works for whoever holds it until it ends. Where only known workloads reach the store, a copied key
is of no use elsewhere. The same holds for the store's administrator keys.

**The setting.** For the development store, `networkPolicy.enabled: true` in the Sjöbod chart. It admits Sjöbod's own pods, and
`networkPolicy.objectStoreExtraFrom` admits each further workload. Name its namespace and its pods both
([`locked-jobs-store.yaml`](https://github.com/AI-Riksarkivet/sjobod/blob/main/deploy/platform-security/locked-jobs-store.yaml)):

```yaml
--8<-- "deploy/platform-security/locked-jobs-store.yaml"
```

The platform's own store needs the same rule where it runs: a policy on its pods, or the cloud's own (a private endpoint and a
bucket policy). No setting of Sjöbod's reaches it. Everybody who reads unlocked tables with a key has to be admitted too.

**What it does not do.** The rule goes by labels, and a pod chooses its own. Whoever may start pods in a namespace on the list, or
in Sjöbod's own, can take the label of an admitted one and reach the store. Who may start pods there is Kubernetes' access control
(RBAC).

**See that it works.** From a pod that is not on the list, a connection to the store times out, and Cilium records the refusal:

```bash
kubectl -n kube-system exec daemonset/cilium -c cilium-agent -- hubble observe --verdict DROPPED --last 20
```

The weekly run does this from a pod without a rule in Sjöbod's own namespace, from the neighbour of a named job, and from a pod
with the job's name in another namespace. The agent sees its own node alone,
so ask the one on the pod's node.

## Only the catalog reaches OpenFGA

**Why.** What a lock refuses is decided in OpenFGA, and any caller that OpenFGA admits may write there. So whoever can write there
can open a lock until the catalog's next comparison.

**The setting.** Where the chart runs OpenFGA (`openfga.enabled`), `networkPolicy.enabled: true` admits the catalog and the Job that
publishes the model, and nobody else. The platform's own OpenFGA needs the same rule, and should admit only
[the two accounts](runbooks/RUNBOOK-prod-install.md#2-render-the-provisioning-documents-offline) the install names.

**What it does not do.** This rule goes by a label too. Whoever may start pods in Sjöbod's namespace can take the catalog's and reach
OpenFGA.

**See that it works.** From any other pod, a connection to OpenFGA's port (8080, or 8081 for gRPC) times out. The weekly run tries both
ports from maintenance, from a pod without a rule in Sjöbod's namespace, and from another namespace. An alert
`LockChangedOutsideItsDoors` means that somebody got past
([what to do](runbooks/RUNBOOK-oncall.md#a-lock-was-changed-past-the-catalog)).

## A job that reads locked rows sends nothing out

**Why.** An upkeep account reads the files it tends, and a pipeline reads the rows. The lakehouse cannot see what they do with them.

**The setting.** Run these jobs in a namespace of their own, with Kubernetes' own Pod Security label
([`locked-jobs-namespace.yaml`](https://github.com/AI-Riksarkivet/sjobod/blob/main/deploy/platform-security/locked-jobs-namespace.yaml)):

```yaml
--8<-- "deploy/platform-security/locked-jobs-namespace.yaml"
```

The network policy below needs the label. It is a policy for pods, and a pod on the host's network (`hostNetwork: true`) counts as the
host, which [Cilium's host policies](https://docs.cilium.io/en/stable/security/host-firewall/) alone apply to. Such a pod would reach
everything. The [`restricted` level](https://kubernetes.io/docs/concepts/security/pod-security-standards/) refuses it, and asks each
job to run without root, with no added rights and with a seccomp profile. `baseline` refuses the host's network too, if a job cannot
meet that. Whoever may change the namespace can take the label off.

Then let the jobs reach the cluster's DNS, the catalog and the store alone
([`locked-jobs-network.yaml`](https://github.com/AI-Riksarkivet/sjobod/blob/main/deploy/platform-security/locked-jobs-network.yaml)):

```yaml
--8<-- "deploy/platform-security/locked-jobs-network.yaml"
```

- The first rule answers only names in Sjöbod's namespace, `default` here. Without it a job could hide rows in the names it asks
  for. It needs Cilium's DNS proxy, which is part of the agent and on by default (`l7Proxy`). Envoy is not
  needed for it.
- Give the jobs full names, such as `sjobod-catalog.default.svc.cluster.local`, and `ndots: "1"` in their `dnsConfig`. Otherwise
  the resolver first tries longer names, which this rule refuses, and some images stop there
  ([Cilium on DNS policies](https://docs.cilium.io/en/stable/security/policy/layer7/)).
- The address of the store is the one the catalog writes into each key (`vending.endpoint`). For a store outside the cluster, put
  a `toFQDNs` rule with its name in place of the last one, and add the name to the DNS rule. A public cloud serves everybody's
  buckets under one name. There, only the cloud's own rules can say that a job writes to your buckets alone.
- A pipeline that only reads rows through the catalog needs no store: leave the last rule out.

**See that it works.** In a pod of that namespace, the first line answers `open` and the second fails:

```bash
python -c "import socket; socket.create_connection(('sjobod-catalog.default.svc.cluster.local', 2333), 5); print('open')"
python -c "import socket; socket.create_connection(('example.org', 443), 5); print('open')"
```

Try the second with an address in place of the name too, since a refused name alone does not prove that connections are refused.
The weekly run tries both, a name in another namespace, another service and the node, and that a job on the host's network is
refused. Its development store gives out keys for an
address on the node, so it opens connections to the store and runs no whole job.

## Only the store uses its administrator keys

**Why.** The store's administrator reads every file, and the store asks nobody about locks. On the development store these keys
also sign every temporary key.

**The setting.** This concerns a store that runs in the cluster. Give it a namespace of its own, where nobody else may start
pods or read Secrets. That is the stronger half, and it is Kubernetes' own access control (RBAC). Then refuse the keys to every
other pod. Here with the names of the development store, whose Secret lies in Sjöbod's namespace
([`kyverno-store-keys.yaml`](https://github.com/AI-Riksarkivet/sjobod/blob/main/deploy/platform-security/kyverno-store-keys.yaml)):

```yaml
--8<-- "deploy/platform-security/kyverno-store-keys.yaml"
```

Put your own namespace, accounts and Secret in it. A pod chooses its account itself, so whoever may start pods in that namespace
can take the name of an admitted one, and whoever may add a debug container to one of the store's own pods gets the keys there. And
Kyverno judges pods, not people: who may read the Secret is RBAC's alone.

**See that it works.** This asks the cluster and starts nothing. The answer must name the policy `store-administrator-keys`:

```bash
kubectl create --dry-run=server -f - <<'EOF'
apiVersion: v1
kind: Pod
metadata: {name: try, namespace: default}
spec:
  containers:
    - name: try
      image: busybox
      envFrom: [{secretRef: {name: sjobod-object-store-root}}]
EOF
```

If another rule refuses the pod first, give it the security settings that rule asks for.

## What runs beside locked rows

**Why.** A job that starts a program nobody expected, or opens files it has no business with, is the first sign that somebody uses
it for something else.

**Report the programs.** Copy
[`tetragon-locked-jobs.yaml`](https://github.com/AI-Riksarkivet/sjobod/blob/main/deploy/platform-security/tetragon-locked-jobs.yaml), and set
its `namespace` to that of your jobs. It covers every pod there. Start
a shell in a job, and look for it on the agent of the same node:

```bash
kubectl -n kube-system exec daemonset/tetragon -c tetragon -- tetra getevents -o compact --namespace locked-jobs
```

Without Tetragon's runtime hooks a policy misses a container's first programs. Read
[what the hooks can do to a node](OPERATORS.md#runtime-tetragon) before you turn them on.

**Report the files.** Tetragon's own guide shows a policy for
[the files a program opens](https://tetragon.io/docs/use-cases/filename-access/). Take out its `return: true` and `returnArg` first,
because of the fault below.

**Stop a program.** Once the reports have stayed quiet through a whole run of your jobs, a policy can
[end a process](https://tetragon.io/docs/concepts/enforcement/) (`Sigkill`). That does not always undo what the process was just
doing. A compaction that is ended commits nothing, and the table stays as it was.

!!! danger "A fault in the Linux kernel can crash the node"

    A Tetragon policy that watches the **return** of a kernel function (`return: true`) can crash the node when Tetragon is replaced,
    for example at an upgrade. It concerns Linux 6.14 and later without the fix for CVE-2026-156713, which is in 6.18.69 and 7.3.10
    ([cilium/tetragon#6347](https://github.com/cilium/tetragon/issues/6347)). Watch a function's entry instead, as
    `tetragon-locked-jobs.yaml` does, or update the kernel first.

## Files outside the lakehouse

A table can hold pointers to files that lie elsewhere, such as pictures or recordings. A lock covers the table and not those files.
The chart lists which places may be pointed at, and from which warehouses (`vending.externalBlobBases`). Whoever may create a
table in such a warehouse, and knows a file's address, can point a table of their own at the file and read it there.

So give confidential files a place of their own, and approve it for one warehouse in which only cleared people may create tables:

```yaml
vending:
  externalBlobBases:
    "s3://confidential-recordings/": ["research-confidential"]
```

Who reaches that bucket without the lakehouse is the store's to decide.

## Keys given before a lock

A lock refuses new keys from the moment it is placed. A key given before works until it ends. That takes `vending.ttlSeconds` at
most, 900 seconds by default, which is also the least it can be. An upkeep account's key runs on in the same way when the account is
taken off the lock.

- Leave `vending.ttlSeconds` at 900 where tables may be locked later.
- Count the rows as open until that time has passed since the lock was placed. In the audit trail, the `vend_credentials` records for
  the table say who had a key.
- Where that is too long, cut the workloads off from the store
  ([above](#only-known-workloads-reach-the-store)) until it has passed.

What somebody read before the lock, and the tables they made from it, stay as they are. Lock those tables too.

## Whoever can change the locks

- **The place in git.** Who can change a `LakehouseLock` can let themselves in. [OPERATORS.md § 12](OPERATORS.md#locks-in-git) says
  who should write there and who should review.
- **The administrator of the lakehouse** can appoint themselves lock manager. Nothing prevents it, and the alert
  `LockManagerAppointedByHand` tells. Send the alerts to somebody else than the administrator.
