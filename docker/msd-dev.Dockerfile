ARG ACTIONLINT_VERSION=1.7.12
ARG DEBIAN_SNAPSHOT=20261223T023020Z
# QEMU 11.1.x では icount 起動が約 8 倍遅い（第一 bad: 01b223f895、A-profile WFE sleeping。
# docs/experiments/2026-10-31-qemu-1112-bisect.md）。pins-check が新版を検出したら
# `board/cardputerzero/tools/compare-icount.sh <11.0.2 build> <new>`（11.0.2 は
# board/cardputerzero/tools/qemu-bisect/build-qemu.sh v11.0.2 で作成）で icount の
# ready 実時間を比較し、遅延が解消されたか確認してから bump する。
# 11.1.4 は compare-icount の fresh が600秒でtimeoutしたため保留。
# docs/experiments/2026-12-07-dev-image-update.md。次のreleaseで再確認し、bisectは後日行う。
ARG QEMU_VERSION=11.1.3
ARG QEMU_SHA256=5a8289c7940dc77d3873c81a6c29ba3afe1446fc9d36e77fa1658cdbecb84b22
ARG QEMU_SIGNING_FINGERPRINT=CEACC9E15534EBABB82D3FA03353C9CEF108B584

FROM golang:1.27.5-trixie@sha256:9e90ede802d84ae4c908cea5ebd9751386bd5c925d94e51c45b38844341e4e50 AS actionlint
ARG ACTIONLINT_VERSION
ENV CGO_ENABLED=0 GOTOOLCHAIN=local GOFLAGS=-trimpath
RUN go install -ldflags='-s -w' github.com/rhysd/actionlint/cmd/actionlint@v${ACTIONLINT_VERSION}

FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS qemu
ARG DEBIAN_SNAPSHOT
ARG QEMU_VERSION
ARG QEMU_SHA256
ARG QEMU_SIGNING_FINGERPRINT
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN apt-get -o Acquire::Retries=5 update \
    && apt-get -o Acquire::Retries=5 install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY docker/debian.sources /tmp/debian.sources
COPY docker/qemu-signing-key.asc /tmp/qemu-signing-key.asc
COPY docker/qemu-patches/*.patch /tmp/qemu-patches/
RUN rm -f /etc/apt/sources.list /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources \
    && sed "s/@DEBIAN_SNAPSHOT@/${DEBIAN_SNAPSHOT}/g" /tmp/debian.sources \
        > /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=5 update \
    && apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
        apt \
        build-essential \
        curl \
        gnupg \
        gpgv \
        libfdt-dev \
        libglib2.0-dev \
        libpixman-1-dev \
        libslirp-dev \
        libzstd-dev \
        meson \
        ninja-build \
        patch \
        pkg-config \
        python3 \
        python3-venv \
        xz-utils \
        zlib1g-dev \
    && rm -rf /var/lib/apt/lists/* /tmp/debian.sources

WORKDIR /tmp/qemu
RUN set -euxo pipefail \
    && curl --proto '=https' --fail --location --retry 8 --retry-delay 20 --retry-max-time 600 \
        --retry-all-errors "https://download.qemu.org/qemu-${QEMU_VERSION}.tar.xz" \
        -o qemu.tar.xz \
    && curl --proto '=https' --fail --location --retry 8 --retry-delay 20 --retry-max-time 600 \
        --retry-all-errors "https://download.qemu.org/qemu-${QEMU_VERSION}.tar.xz.sig" \
        -o qemu.tar.xz.sig \
    && printf '%s  %s\n' "${QEMU_SHA256}" qemu.tar.xz | sha256sum -c - \
    && mkdir -m 0700 /tmp/qemu-gnupg \
    && export GNUPGHOME=/tmp/qemu-gnupg \
    && gpg --batch --import /tmp/qemu-signing-key.asc \
    && actual_fingerprint="$(gpg --batch --list-keys --with-colons "${QEMU_SIGNING_FINGERPRINT}" | awk -F: '$1 == "fpr" { print $10; exit }')" \
    && test "${actual_fingerprint}" = "${QEMU_SIGNING_FINGERPRINT}" \
    && gpg --batch --export "${QEMU_SIGNING_FINGERPRINT}" > qemu-signing-keyring.gpg \
    && if ! gpgv --status-fd=1 --keyring=/tmp/qemu/qemu-signing-keyring.gpg \
        qemu.tar.xz.sig qemu.tar.xz >gpgv.status 2>gpgv.log; then \
        cat gpgv.log gpgv.status >&2; \
        exit 1; \
    fi \
    && cat gpgv.status \
    && grep -Fq "[GNUPG:] VALIDSIG ${QEMU_SIGNING_FINGERPRINT} " gpgv.status \
    && tar -xJf qemu.tar.xz --strip-components=1 \
    && for patch_file in /tmp/qemu-patches/*.patch; do \
        patch -p1 --forward --batch < "${patch_file}"; \
    done \
    && ./configure \
        --prefix=/opt/qemu \
        --target-list=aarch64-softmmu \
        --enable-plugins \
        --enable-tools \
        --enable-slirp \
        --enable-fdt=system \
        --disable-docs \
        --disable-user \
        --disable-gtk \
        --disable-sdl \
        --disable-vnc \
    && make -j"$(nproc)" \
    && make install \
    && install -d /opt/qemu/lib/qemu-plugins \
    && for plugin_dir in build/contrib/plugins build/tests/tcg/plugins; do \
        if [[ -d "${plugin_dir}" ]]; then \
            find "${plugin_dir}" -maxdepth 1 -type f -name '*.so' \
                -exec install -m 0755 '{}' /opt/qemu/lib/qemu-plugins/ \;; \
        fi; \
    done \
    && find /opt/qemu/bin -maxdepth 1 -type f -executable -exec strip --strip-unneeded '{}' + \
    && find /opt/qemu/lib/qemu-plugins -maxdepth 1 -type f -name '*.so' \
        -exec strip --strip-unneeded '{}' + \
    && version_output="$(/opt/qemu/bin/qemu-system-aarch64 --version)" \
    && grep -Fq "QEMU emulator version ${QEMU_VERSION}" <<< "${version_output}" \
    && machine_help="$(/opt/qemu/bin/qemu-system-aarch64 -machine help)" \
    && grep -Eq '(^|[[:space:]])raspi3ap([[:space:]]|$)' <<< "${machine_help}" \
    && grep -Eq '(^|[[:space:]])raspi3b([[:space:]]|$)' <<< "${machine_help}" \
    && { test -s /opt/qemu/lib/qemu-plugins/libinsn.so \
        || test -s /opt/qemu/lib/qemu-plugins/libhotblocks.so; } \
    && /opt/qemu/bin/qemu-img create -f raw /tmp/qemu-smoke.raw 1M \
    && /opt/qemu/bin/qemu-img info /tmp/qemu-smoke.raw >/dev/null

FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS msd-dev
ARG ACTIONLINT_VERSION

ARG DEBIAN_SNAPSHOT
ARG SHELLCHECK_VERSION=0.12.0
ARG SHELLCHECK_SHA256=28827970d4166f58329182a0593f506ea54b40e34f18414ff43392baff9dc754
ARG SHELLCHECK_ARM64_SHA256=ce1d8583a588c1065afc6808ee2d80746d463228323281e625300b3c5df35491

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

COPY --from=actionlint /go/bin/actionlint /usr/local/bin/actionlint
COPY --from=qemu /opt/qemu /opt/qemu

ARG QEMU_VERSION
ARG QEMU_SHA256
LABEL org.opencontainers.image.source="https://github.com/uist1idrju3i/MSD-Linux" \
      org.opencontainers.image.description="MSD/Linux development tools and test environment" \
      org.opencontainers.image.licenses="GPL-2.0-or-later" \
      msd.qemu.version="${QEMU_VERSION}" \
      msd.qemu.tarball.sha256="${QEMU_SHA256}"

# Bootstrap CA roots from the default deb.debian.org source before using HTTPS snapshots.
RUN apt-get -o Acquire::Retries=5 update \
    && apt-get -o Acquire::Retries=5 install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY docker/debian.sources /tmp/debian.sources
RUN rm -f /etc/apt/sources.list /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources \
    && sed "s/@DEBIAN_SNAPSHOT@/${DEBIAN_SNAPSHOT}/g" /tmp/debian.sources \
        > /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=5 update \
    && apt-get -o Acquire::Retries=5 upgrade -y --no-install-recommends \
    && apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
        apt \
        bc \
        binutils \
        bison \
        bzip2 \
        build-essential \
        bash \
        ca-certificates \
        cmake \
        cpio \
        cryptsetup \
        curl \
        debianutils \
        device-tree-compiler \
        diffutils \
        dosfstools \
        e2fsprogs \
        fdisk \
        file \
        findutils \
        flex \
        g++ \
        gawk \
        gcc \
        git \
        gzip \
        iw \
        libcryptsetup-dev \
        libelf-dev \
        libncurses-dev \
        libssl-dev \
        linux-cpupower \
        make \
        mtools \
        openssl \
        patch \
        perl \
        powertop \
        python3 \
        python3-venv \
        rsync \
        sed \
        squashfs-tools \
        tar \
        unzip \
        wget \
        xz-utils \
    && apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
        libfdt1 \
        libglib2.0-0t64 \
        libpixman-1-0 \
        libslirp0 \
        libzstd1 \
        zlib1g \
    && rm -rf /var/lib/apt/lists/* /tmp/debian.sources

ARG TARGETARCH
# The legacy builder leaves TARGETARCH empty.
RUN target_arch="${TARGETARCH:-$(dpkg --print-architecture)}" \
    && case "${target_arch}" in \
        amd64) \
            SHELLCHECK_ARCH=x86_64; \
            SHELLCHECK_EXPECTED_SHA256="${SHELLCHECK_SHA256}"; \
            ;; \
        arm64) \
            SHELLCHECK_ARCH=aarch64; \
            SHELLCHECK_EXPECTED_SHA256="${SHELLCHECK_ARM64_SHA256}"; \
            ;; \
        *) \
            printf 'Unsupported target architecture: %s\n' "${target_arch}" >&2; \
            exit 1; \
            ;; \
    esac \
    && curl --fail --location --retry 8 --retry-delay 20 --retry-max-time 600 \
        --retry-all-errors \
        "https://github.com/koalaman/shellcheck/releases/download/v${SHELLCHECK_VERSION}/shellcheck-v${SHELLCHECK_VERSION}.linux.${SHELLCHECK_ARCH}.tar.xz" \
        -o /tmp/shellcheck.tar.xz \
    && printf '%s  %s\n' "${SHELLCHECK_EXPECTED_SHA256}" /tmp/shellcheck.tar.xz \
        | sha256sum -c - \
    && tar -xJf /tmp/shellcheck.tar.xz -C /tmp --strip-components=1 \
        "shellcheck-v${SHELLCHECK_VERSION}/shellcheck" \
    && install -m 0755 /tmp/shellcheck /usr/local/bin/shellcheck \
    && rm -f /tmp/shellcheck.tar.xz /tmp/shellcheck

COPY .github/zizmor-requirements.txt /tmp/zizmor-requirements.txt
RUN python3 -m venv /opt/zizmor \
    && /opt/zizmor/bin/pip install --only-binary=:all: --no-cache-dir \
        --require-hashes -r /tmp/zizmor-requirements.txt \
    && ln -s /opt/zizmor/bin/zizmor /usr/local/bin/zizmor \
    && rm -rf /opt/zizmor/bin/pip* /opt/zizmor/lib/python3.*/site-packages/pip* \
    && rm -f /tmp/zizmor-requirements.txt \
    && rm -rf /root/.cache \
    && test ! -e /root/.cache \
    && printf '%s\n' 'name: smoke' 'on: workflow_dispatch' 'permissions: {}' \
        'jobs:' '  smoke:' '    runs-on: ubuntu-26.04' \
        '    steps:' '      - run: echo ok' \
        | /usr/local/bin/zizmor --offline --no-progress --format=json -

RUN printf '\nUMASK 027\n' >> /etc/login.defs \
    && ln -s /opt/qemu/bin/qemu-system-aarch64 /usr/local/bin/qemu-system-aarch64 \
    && ln -s /opt/qemu/bin/qemu-img /usr/local/bin/qemu-img \
    && groupadd --gid 1000 builder \
    && useradd --uid 1000 --gid 1000 --create-home --home-dir /home/builder \
        --shell /bin/bash builder

WORKDIR /work
USER builder

RUN qemu-system-aarch64 --version \
    && qemu-img --version \
    && actionlint -version \
    && shellcheck --version \
    && zizmor --version \
    && make --version | head -1 \
    && gcc --version | head -1 \
    && python3 --version
