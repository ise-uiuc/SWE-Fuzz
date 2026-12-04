# The pinned environment (docker/env.lock): one image for target builds, the developer-test runs, the agent's session
# and every scoring run. Base image by digest, packages from one Ubuntu snapshot, gcc/gcov 11.4 as cc/gcc/c++/gcov, the
# pinned claude binary. Built by docker/build.sh (`swefuzz setup env`), which passes the lock's values and labels the
# image with the hash of this file and entry.sh; `swefuzz doctor` recomputes the fingerprint inside the image.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG DEBIAN_FRONTEND=noninteractive
ARG APT_SNAPSHOT
ARG GCC_VERSION
ARG UID=1000
ARG GID=1000
ARG USER=agent
# The base image has no CA bundle and the snapshot service is https-only: a bootstrap bundle from the build host
# lets apt start; the snapshot's ca-certificates package then replaces it.
COPY ca-bootstrap.crt /etc/ssl/certs/ca-certificates.crt
RUN s="https://snapshot.ubuntu.com/ubuntu/${APT_SNAPSHOT}" \
    && printf 'deb %s jammy main universe\ndeb %s jammy-updates main universe\ndeb %s jammy-security main universe\n' "$s" "$s" "$s" \
       > /etc/apt/sources.list \
    && apt-get -o Acquire::Check-Valid-Until=false update \
    && apt-get install -y --no-install-recommends \
      build-essential gcc-11 g++-11 cpp-11 make autoconf automake libtool pkg-config flex bison tcl tcl-dev git rsync \
      zlib1g-dev gawk xxd file strace ltrace bc diffutils procps psmisc bsdmainutils perl python3 xz-utils zstd \
      ca-certificates iptables less zlib1g libxcb1 libxau6 libxdmcp6 libbsd0 \
    && rm -rf /var/lib/apt/lists/* \
    && for t in gcc g++ cpp gcov gcov-dump gcov-tool; do ln -sf "/usr/bin/$t-11" "/usr/bin/$t"; done \
    && ln -sf /usr/bin/gcc /usr/bin/cc && ln -sf /usr/bin/g++ /usr/bin/c++ \
    && gcc --version | head -1 | grep -q " ${GCC_VERSION}\$" && gcov --version | head -1 | grep -q " ${GCC_VERSION}\$" \
    && groupadd -g "$GID" "$USER" && useradd -m -u "$UID" -g "$GID" -s /bin/bash "$USER"
COPY claude /usr/local/bin/claude
COPY entry.sh /usr/local/sbin/sandbox-entry
RUN chmod 755 /usr/local/bin/claude /usr/local/sbin/sandbox-entry \
    && { echo "pkg_sha256=$(dpkg-query -W -f '${Package}=${Version}\n' | LC_ALL=C sort | sha256sum | cut -d' ' -f1)"; \
         echo "gcov_sha256=$(sha256sum "$(readlink -f /usr/bin/gcov)" | cut -d' ' -f1)"; \
         echo "claude_sha256=$(sha256sum /usr/local/bin/claude | cut -d' ' -f1)"; \
         echo "gcc_version=$(gcc -dumpfullversion)"; } > /etc/swefuzz-env
ENV LANG=C.UTF-8
ENTRYPOINT ["/usr/local/sbin/sandbox-entry"]
