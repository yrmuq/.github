FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd AS packages
RUN apt-get -o Acquire::Retries=3 --error-on=any update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
FROM scratch
COPY --from=packages / /
CMD ["/usr/bin/printf","ready"]
