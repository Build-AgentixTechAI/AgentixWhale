# The 02#2 egress check's container (engine/GATES.md section 5). Official Ubuntu 24.04, pinned by the index digest
# read from registry-1.docker.io (library/ubuntu:24.04, 1 Jan 2027); packages only from Ubuntu's signed archive.
FROM ubuntu@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09
RUN apt-get update \
 && apt-get install -y --no-install-recommends strace iproute2 python3 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --create-home --shell /usr/sbin/nologin egress
USER 10001:10001
WORKDIR /home/egress
