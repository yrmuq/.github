FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd AS builder
RUN --mount=type=bind,source=tests/container/ubuntu.txt,target=/tmp/ubuntu.txt \
    apt-get -o Acquire::Retries=3 --error-on=any update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends jq \
    && jq -nr '"ready"' > /ready

FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd AS packages
RUN --mount=type=bind,source=tests/container/ubuntu.txt,target=/tmp/ubuntu.txt \
    apt-get -o Acquire::Retries=3 --error-on=any update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
COPY --from=builder /ready /ready

FROM scratch
COPY --from=packages / /
CMD ["/usr/bin/cat","/ready"]
