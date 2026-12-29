# The NATS auth-callout signer of the development fixture and the nats-auth lane (deploy/fixtures/nats/callout). A platform
# runs its own.
FROM golang:1.27.5-alpine@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS build
WORKDIR /src
COPY deploy/fixtures/nats/callout/go.mod deploy/fixtures/nats/callout/go.sum ./
RUN go mod download
COPY deploy/fixtures/nats/callout/*.go ./
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/bus-signer .

FROM gcr.io/distroless/static-debian13:nonroot@sha256:8ce6dd87e9823c5b48dcfb2c8604714ccb351ce59607327bcc4957448da279b5

LABEL org.opencontainers.image.title="bus-signer" \
      org.opencontainers.image.description="Development stand-in for a NATS auth-callout signer (TokenReview to a scoped, short-lived bus user)"

COPY --from=build /out/bus-signer /bus-signer
USER nonroot:nonroot
ENTRYPOINT ["/bus-signer"]
