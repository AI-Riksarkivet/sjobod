# The lakehouse's services. The chart runs the catalog and maintenance from this one image, each with its own command. The
# build context is the repository root.

# ── builder ──────────────────────────────────────────────────────────────────
FROM ghcr.io/astral-sh/uv:0.14.0-python3.15-trixie-slim@sha256:864fec3566dc96fed76c6cc5aeb3b7d4f508f857b9ab976f418afcc502baafcf AS builder

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Third-party packages first, in a layer of their own. This stage has no compiler, so every package needs a wheel for both
# arm64 and x86_64.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=packages,target=packages \
    --mount=type=bind,source=services,target=services \
    uv sync --frozen --no-dev --no-install-workspace --no-editable \
        --package catalog --package maintenance

# --no-editable puts the workspace members inside the venv, which is all the final stage copies. --no-cache keeps them out of
# the cache other builds share: uv knows a source directory again by its path and the time of its pyproject.toml, so of two
# trees built at once, one can be given the other's package (measured with uv 0.13: 2 of 300 pairs).
COPY pyproject.toml uv.lock ./
COPY packages packages
COPY services services
RUN uv sync --locked --no-dev --no-editable --no-cache \
        --package catalog --package maintenance

RUN find / -xdev -perm /6000 -type f -exec chmod a-s {} + 2>/dev/null || true

# ── final ────────────────────────────────────────────────────────────────────
FROM python:3.15-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS final

ARG BUILD_DATE
ARG VCS_REF
ARG VERSION
LABEL org.opencontainers.image.title="lance-rest-catalog" \
      org.opencontainers.image.description="Lance lakehouse image — REST catalog + maintenance worker; one image, a command per container" \
      org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.revision="${VCS_REF}" \
      org.opencontainers.image.version="${VERSION}"

# `apt-get upgrade` takes Debian's security fixes, which the Python image gets only when it is rebuilt.
# hadolint ignore=DL3008  # Reason: tini has no stable version pin in apt on slim; pinning would break on next base image update.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends tini \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -r -u 10001 --no-create-home --shell /usr/sbin/nologin app

# Nothing here runs pip, and the image scan reports the packages it bundles. The checks fail the build if a new base image
# keeps a copy somewhere else.
RUN rm -rf /usr/local/lib/python3*/site-packages/pip /usr/local/lib/python3*/site-packages/pip-*.dist-info \
           /usr/local/lib/python3*/ensurepip /usr/local/bin/pip /usr/local/bin/pip3* \
    && ! python3 -c "import pip" 2>/dev/null \
    && test -z "$(find /usr/local \( -name 'pip-*.whl' -o -name 'pip-*.dist-info' \) -print -quit)"

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
# OpenBLAS (numpy) and pyarrow size their thread pools to the CPUs of the node, whatever the pod's quota. Both read this
# variable. The pool gate below checks them.
ENV OMP_NUM_THREADS=1
# libpq reads the trust store of `sslrootcert=system` through the OpenSSL psycopg-binary bundles (3.3.11), whose built-in
# directory does not exist here. Without this variable, Postgres's certificate is refused.
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
# At Lance's default level, a `lance::error` line quotes the value of a row whose cast failed (pylance 15.0.0), and the two
# `commit` loggers call each commit that the catalog takes from Lance a failed one. Lance reads this variable when it is
# imported. The chart's `observability.lanceLog` replaces it.
ENV LANCE_LOG=warn,lance::error=off,lance_table::io::commit::external_manifest=error,lance_table_runtime::commit::publish=error

WORKDIR /srv
# Root owns the venv, so the app's user cannot change its own code.
COPY --from=builder --link /opt/venv /opt/venv

# ── the import gate ──────────────────────────────────────────────────────────
# Fails the build when a module imports a package this image does not install (.docker/import-gate.py). `lakehouse` is named
# because the chart runs modules of it directly. `--absent` names packages that must not ship.
COPY .docker/import-gate.py /tmp/import-gate.py
RUN --network=none /opt/venv/bin/python /tmp/import-gate.py catalog maintenance lakehouse --absent lancedb openlineage && rm /tmp/import-gate.py

# ── the pool gate ────────────────────────────────────────────────────────────
RUN --network=none --mount=type=bind,source=.docker/pool-gate.py,target=/tmp/pool-gate.py \
    /opt/venv/bin/python /tmp/pool-gate.py

# No file needs setuid or setgid here, and either would let a process gain privileges. A RUN of its own, so `|| true` hides
# no other failure.
RUN find / -xdev -perm /6000 -type f -exec chmod a-s {} + || true

# The catalog answers it at /management/v1/me.
ENV SJOBOD_IMAGE_VERSION="${VERSION}"

# A number, because the kubelet refuses a pod with `runAsNonRoot` whose image names its user (CreateContainerConfigError).
USER 10001
EXPOSE 2333

# Kubernetes uses /readyz. This is what a Dagger lane waits for before it calls the catalog.
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=5 \
    CMD ["python", "-c", "import socket,sys; s=socket.socket(); s.settimeout(2); s.connect(('127.0.0.1',2333)); s.close()"]

ENTRYPOINT ["tini", "--"]
# The same parser and header limit the chart starts it with (`sjobod.headerLimitArgs`).
CMD ["uvicorn", "catalog.main:app", "--host", "0.0.0.0", "--port", "2333", "--http", "h11", "--h11-max-incomplete-event-size", "65536"]
