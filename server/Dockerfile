# SPDX-License-Identifier: AGPL-3.0-or-later
# One file, and nothing around it: no shell, no system, no packages that need updates. It is built on the computer that builds, for the processor that will
# run it, so this makes amd64 and arm64 without emulation. The file is the same as the one in the releases: docker build --target file --output . server
FROM --platform=$BUILDPLATFORM golang:1.27-alpine AS build
ARG TARGETARCH VERSION=dev
WORKDIR /server
COPY go.mod go.sum ./
RUN go mod download
COPY *.go welcome.html ./
RUN CGO_ENABLED=0 GOOS=linux GOARCH=$TARGETARCH go build -trimpath -buildvcs=false -ldflags "-s -w -X main.version=$VERSION" -o /out/librewispr-server . && mkdir /out/data

FROM scratch AS file
COPY --from=build /out/librewispr-server /

FROM scratch
LABEL org.opencontainers.image.title="LibreWispr server" \
      org.opencontainers.image.description="Keeps LibreWispr the same on all of a person's devices, without being able to read any of it" \
      org.opencontainers.image.source="https://github.com/librewispr-org/librewispr-app" \
      org.opencontainers.image.documentation="https://librewispr.org/docs/self-hosting.html" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later"
COPY --from=build /out/librewispr-server /usr/local/bin/
COPY LICENSE /
COPY --from=build --chown=10001:10001 --chmod=700 /out/data /data
# It starts as root, takes over the data folder if nobody owns it, and then goes on as the folder's owner, without any rights
ENV PATH=/usr/local/bin LIBREWISPR_CONTAINER=1 LIBREWISPR_DATA=/data TMPDIR=/data GOMEMLIMIT=400MiB
VOLUME /data
EXPOSE 8000 80 443
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD ["librewispr-server", "health"]
ENTRYPOINT ["librewispr-server"]
