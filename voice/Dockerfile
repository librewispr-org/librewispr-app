# SPDX-License-Identifier: AGPL-3.0-or-later
# Built from this folder: docker build -t librewispr-voice .
FROM golang:1.27-alpine AS build
ARG VERSION=dev
WORKDIR /src
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -ldflags "-s -w -X main.version=$VERSION" -o /librewispr-voice ./cmd/librewispr-voice

# The engine comes later, with the models: llama.cpp for the card that is found. Here is only what it needs: Vulkan for AMD and Intel, OpenMP and OpenSSL,
# and ffmpeg for recordings of all kinds.
# For NVIDIA cards, Docker brings the driver along.
FROM debian:13-slim
LABEL org.opencontainers.image.title="LibreWispr voice server" \
      org.opencontainers.image.source="https://github.com/librewispr-org/librewispr-app" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later"
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates ffmpeg libgomp1 libssl3t64 libstdc++6 libvulkan1 mesa-vulkan-drivers && rm -rf /var/lib/apt/lists/*
COPY --from=build /librewispr-voice /usr/local/bin/
ENV LIBREWISPR_CONTAINER=1 LIBREWISPR_VOICE_DATA=/data
VOLUME /data
EXPOSE 8645
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD ["librewispr-voice", "health"]
ENTRYPOINT ["librewispr-voice"]
