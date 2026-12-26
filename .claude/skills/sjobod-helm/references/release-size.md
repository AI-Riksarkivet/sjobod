# The release object has a hard ceiling: what fills it, and how to measure it

Helm stores every revision as ONE Kubernetes object, `Secret sh.helm.release.v1.sjobod.v<N>`, holding
`base64(gzip(json(release)))`. The API server refuses any Secret over **1,048,576 bytes**. It is a
hard-coded API-server validation constant: not an etcd setting, not tunable, and the `configmap`
driver has the same cap. `--history-max` limits how MANY revisions are kept, never how big one is.

**What is stored:** `manifest` + `chart.templates` + `chart.files` + `hooks` + `config`.
**What is NOT stored:** subchart tarballs. `Chart.dependencies` is an unexported field in Helm's
`pkg/chart/chart.go`, so everything under `chart/charts/` is invisible to the JSON. Their *rendered*
output reaches the manifest; their source costs nothing.

With every operator, the compute engine, the telemetry chain and the development stand-ins out of the chart (ADR 0153),
a release packs to about a third of the ceiling.

With operators as subcharts a release stood at 96.3% of the ceiling, which is why none goes back in:

| part | share of the packed ceiling |
|---|---|
| Sjöbod's own 63 templates | ~50% — 299 KB of it `{{/* */}}` comments, stored in full every revision |
| Kueue's templated CRDs (manifest) | ~24% |
| the other seven subcharts together | ~5.5% |

**`values.yaml` prose is free** — it is stored as a parsed map, comments dropped. **Template prose is not** (ADR 0153),
so a template carries a `{{/* */}}` comment only on a line the next editor would get wrong: a template's rationale lives
in `docs/chart/templates/<template>.md`, one section per template line it explains, and each setting carries a one-line
`# --` comment directly above its key in `values.yaml`, from which helm-docs generates `chart/README.md` (`make
chart-docs`; `make chart-docs-check`, in `make check` and `dagger call charts`, fails on a stale README or a value with
no description). A section banner in `values.yaml` is `# ===`, never `# ---`: helm-docs reads any `# --` line as the
start of a description. The environment overlays live in `deploy/` (`values-local.yaml`, `values-prod.yaml`,
`values-live-pins.yaml`), outside `chart.files`. A YAML `#` comment inside a template is different: it is part of the
rendered manifest, so moving one changes what is deployed. An empty `{{/**/}}` left in a template is load-bearing
whitespace control: deleting it lets a neighbouring `-}}` trim text the comment shields.

**Measure before applying, the way Helm's Go code encodes it:**

```bash
bash scripts/helm.sh upgrade sjobod ./chart --reset-then-reuse-values --set image.tags.<stem>=<tag> \
  --dry-run=server -o json > /tmp/rel.json
```

then pack it as Go does: compact JSON with `<`, `>`, `&` escaped to `\u003c` `\u003e` `\u0026`, UTF-8 kept, gzip,
base64. Helm writes with Go's `gzip.BestCompression` (`pkg/storage/driver/util.go:43`), and Go's deflate and Python's
zlib do not produce the same size at any level: Python at level 6 read 1,044,692 bytes for a release stored at
1,047,760, 3,068 short. So take the LIVE revision's stored size (the decoded `data.release` of
`sh.helm.release.v1.sjobod.v<N>`) and add the difference your change makes to the Python-packed render; an absolute
Python number reads "fits" for a revision the API server refuses. Python's default `gzip.compress` is level 9 and **under-counts
further**.

`.helmignore` keeps non-runtime files out of `chart.files`. The alert rules are not chart files at all:
`deploy/alerting/rules.yml` is an artefact the platform's evaluator loads.

**Answer the ceiling by removing what fills it, not by trimming around it**: what fills it is rendered output and
template source (above), never `chart/charts/*.tgz`, which by Helm's source is not stored. ADR 0153
holds the decision; the release stays in Helm's default Secret storage (`scripts/helm.sh`).
