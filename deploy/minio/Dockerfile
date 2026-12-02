ARG BUILD_IMAGE=golang:1.24-alpine
ARG RUNTIME_IMAGE=alpine:3.22

FROM ${BUILD_IMAGE} AS builder
ENV CGO_ENABLED=0 GOBIN=/out
# Community images were withdrawn. Build the pinned upstream release from Go modules.
RUN go install -trimpath github.com/minio/minio@RELEASE.2025-10-15T17-29-55Z

FROM ${RUNTIME_IMAGE}
RUN apk add --no-cache ca-certificates curl
COPY --from=builder /out/minio /usr/local/bin/minio
ENTRYPOINT ["minio"]
