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
| Somebody not cleared asks for rows, or for a key to a locked table's files | the lakehouse | not by this run; the catalog's own tests do |
| A key copied out of a job is used from somewhere else | [Cilium](#only-known-workloads-reach-the-store): only known workloads reach the store | for the development store |
| Somebody writes to OpenFGA past the catalog, and opens a lock | [Cilium](#only-the-catalog-reaches-openfga): only the catalog reaches it. The lakehouse mends the lock within five minutes and raises an alarm | no |
| A job that reads locked rows sends them out | [Cilium](#a-job-that-reads-locked-rows-sends-nothing-out): it reaches the catalog and the store alone | no |
| A pod takes the store's administrator keys | [Kyverno](#only-the-store-uses-its-administrator-keys): only the store's own workloads start with them | no |
| A changed image runs under Sjöbod's name | [Kyverno's signature rule](OPERATORS.md#admission-kyverno) | an unsigned image is refused; that a released one is admitted is not proven yet |
| Another program runs in one of Sjöbod's pods | [Tetragon](OPERATORS.md#runtime-tetragon) reports it | yes |
| Another program runs in a job that reads locked rows | [Tetragon](#what-runs-beside-locked-rows) reports it, or stops it | no |
| Somebody cleared passes on what they read | nobody. The audit trail shows which tables they read | |

## Only known workloads reach the store

**Why.** A key to a table's files works for whoever holds it until it ends. Where only known workloads reach the store, a copied key
is of no use elsewhere. The same holds for the store's administrator keys.

**The setting.** For the development store, `networkPolicy.enabled: true` in the Sjöbod chart. It admits Sjöbod's own pods, and
`networkPolicy.objectStoreExtraFrom` admits each further workload. Name its namespace and its pods both:

```yaml
networkPolicy:
  enabled: true
  objectStoreExtraFrom:
    - namespaceSelector:
        matchLabels: {kubernetes.io/metadata.name: locked-jobs}
      podSelector:
        matchLabels: {app.kubernetes.io/name: compaction}
```

The platform's own store needs the same rule where it runs: a policy on its pods, or the cloud's own (a private endpoint and a
bucket policy). No setting of Sjöbod's reaches it. Everybody who reads unlocked tables with a key has to be admitted too.

**See that it works.** From a pod that is not on the list, a connection to the store times out, and Cilium records the refusal:

```bash
kubectl -n kube-system exec daemonset/cilium -c cilium-agent -- hubble observe --verdict DROPPED --last 20
```

The weekly run does this from another namespace, and from a pod without a rule in Sjöbod's own. The agent sees its own node alone,
so ask the one on the pod's node.

## Only the catalog reaches OpenFGA

**Why.** What a lock refuses is decided in OpenFGA, and any caller that OpenFGA admits may write there. So whoever can write there
can open a lock until the catalog's next comparison.

**The setting.** Where the chart runs OpenFGA (`openfga.enabled`), `networkPolicy.enabled: true` admits the catalog and the Job that
publishes the model, and nobody else. The platform's own OpenFGA needs the same rule, and should admit only
[the two accounts](runbooks/RUNBOOK-prod-install.md#2-render-the-provisioning-documents-offline) the install names.

**See that it works.** From any other pod, a connection to OpenFGA's port (8080, or 8081 for gRPC) times out. An alert
`LockChangedOutsideItsDoors` means that somebody got past
([what to do](runbooks/RUNBOOK-oncall.md#a-lock-was-changed-past-the-catalog)).

## A job that reads locked rows sends nothing out

**Why.** An upkeep account reads the files it tends, and a pipeline reads the rows. The lakehouse cannot see what they do with them.

**The setting.** Run these jobs in a namespace of their own, and let them reach the cluster's DNS, the catalog and the store alone:

```yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: nothing-leaves
  namespace: locked-jobs
spec:
  endpointSelector: {}
  egress:
    - toEndpoints:
        - matchLabels:
            k8s:io.kubernetes.pod.namespace: kube-system
            k8s:k8s-app: kube-dns
      toPorts:
        - ports: [{port: "53", protocol: ANY}]
          rules:
            dns:
              - matchPattern: "*.default.svc.cluster.local"
    - toEndpoints:
        - matchLabels:
            k8s:io.kubernetes.pod.namespace: default
            k8s:app.kubernetes.io/component: catalog
      toPorts:
        - ports: [{port: "2333", protocol: TCP}]
    - toEndpoints:
        - matchLabels:
            k8s:io.kubernetes.pod.namespace: default
            k8s:app.kubernetes.io/component: rustfs
      toPorts:
        - ports: [{port: "9000", protocol: TCP}]
```

- The first rule answers only names in Sjöbod's namespace, `default` here. Without it a job could hide rows in the names it asks
  for. It needs Cilium's DNS proxy (`l7Proxy`, on by default, and off on the weekly run's cluster).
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

## Only the store uses its administrator keys

**Why.** The store's administrator reads every file, and the store asks nobody about locks. On the development store these keys
also sign every temporary key.

**The setting.** This concerns a store that runs in the cluster. Give it a namespace of its own, where nobody else may start
pods or read Secrets. That is the stronger half, and it is Kubernetes' own access control (RBAC). Then refuse the keys to every
other pod. Here with the names of the development store, whose Secret lies in Sjöbod's namespace:

```yaml
apiVersion: policies.kyverno.io/v1
kind: ValidatingPolicy
metadata:
  name: store-administrator-keys
spec:
  validationActions: [Deny]
  failurePolicy: Fail
  matchConstraints:
    resourceRules:
      - apiGroups: [""]
        apiVersions: [v1]
        operations: [CREATE, UPDATE]
        resources: [pods, pods/ephemeralcontainers]
  matchConditions:
    - name: in-the-stores-namespace
      expression: "request.namespace == 'default'"
    - name: not-the-stores-own-accounts
      expression: "!(object.spec.?serviceAccountName.orValue('default') in ['sjobod-rustfs', 'sjobod-sa-hooks'])"
  variables:
    - name: keys
      expression: "'sjobod-object-store-root'"
    - name: containers
      expression: >-
        object.spec.containers + object.spec.?initContainers.orValue([]) + object.spec.?ephemeralContainers.orValue([])
    - name: mounted
      expression: >-
        object.spec.?volumes.orValue([]).exists(v, v.?secret.?secretName.orValue('') == variables.keys
        || v.?projected.?sources.orValue([]).exists(s, s.?secret.?name.orValue('') == variables.keys))
    - name: inTheEnvironment
      expression: >-
        variables.containers.exists(c,
        c.?env.orValue([]).exists(e, e.?valueFrom.?secretKeyRef.?name.orValue('') == variables.keys)
        || c.?envFrom.orValue([]).exists(e, e.?secretRef.?name.orValue('') == variables.keys))
  validations:
    - expression: "!variables.mounted && !variables.inTheEnvironment"
      message: "only the object store's own workloads may use its administrator keys"
```

Put your own namespace, accounts and Secret in it. A pod chooses its account itself, so whoever may start pods in that namespace
can take the name of an admitted one. And Kyverno judges pods, not people: who may read the Secret is RBAC's alone.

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
[`tetragon-programs.yaml`](https://github.com/AI-Riksarkivet/sjobod/blob/main/deploy/platform-security/tetragon-programs.yaml), and set
its `namespace` and `podSelector` to those of your jobs. The weekly run tries this file on Sjöbod's own pods and not on jobs. Start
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
    `tetragon-programs.yaml` does, or update the kernel first.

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
