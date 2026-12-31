FROM mcr.microsoft.com/dotnet/sdk:10.0.404-noble@sha256:cf3f65c82e25016f002204a1940137934f5a368b4fa7084b6b744b08a4832eff

ENV RUSTUP_HOME=/usr/local/rustup \
    CARGO_HOME=/usr/local/cargo \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1 \
    DOTNET_GENERATE_ASPNET_CERTIFICATE=false \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH=/opt/um-ci/bin:/usr/local/cargo/bin:$PATH

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl gnupg \
        build-essential clang-18 lld-18 libclang-rt-18-dev llvm-18-dev libz3-dev z3 \
        openjdk-17-jdk-headless openjdk-17-source cmake meson ninja-build \
        pkg-config libboost-dev libcurl4-openssl-dev libjson-c-dev libsqlite3-dev libssl-dev zlib1g-dev \
        python3 python3-dev python3-venv \
    && ln -s /usr/bin/clang-18 /usr/local/bin/clang \
    && ln -s /usr/bin/clang++-18 /usr/local/bin/clang++ \
    && ln -s /usr/bin/ld.lld-18 /usr/local/bin/ld.lld \
    && rm -rf /var/lib/apt/lists/*

# Install Node.js 22 LTS (Ubuntu noble apt ships Node 18, which lacks Array.prototype.toSorted)
# and TypeScript 5 (typescript@7 has no typescript.js for node_toolchain.py).
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && npm install -g typescript@5 \
    && npm cache clean --force \
    && chmod -R a+rX /usr/lib/node_modules/typescript \
    && rm -rf /var/lib/apt/lists/* \
    && node --version \
    && tsc --version

# Install Rust 1.85.0 via rustup (Ubuntu noble apt ships rustc 1.75, which lacks
# core::mem::offset_of! and f64::round_ties_even from 1.77 and u64::isqrt from 1.84).
# World-readable/executable under /usr/local so non-root `docker run --user` works.
RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
        | sh -s -- -y --no-modify-path --profile minimal --default-toolchain 1.85.0 \
    && chmod -R a+rX /usr/local/rustup /usr/local/cargo \
    && rustc --version \
    && cargo --version

# The crates of the Rust front end: the suite builds it without a network.
COPY compiler_pipeline/rust_c/rust_ast_tool /tmp/rust_ast_tool
RUN cargo fetch --locked --manifest-path /tmp/rust_ast_tool/Cargo.toml \
    && chmod -R a+rX /usr/local/cargo \
    && rm -rf /tmp/rust_ast_tool

COPY ci/requirements.txt /tmp/um-ci-requirements.txt
RUN python3 -m venv /opt/um-ci \
    && /opt/um-ci/bin/pip install --no-cache-dir 'setuptools>=75' wheel -r /tmp/um-ci-requirements.txt \
    && rm -f /tmp/um-ci-requirements.txt

WORKDIR /engine
