FROM mcr.microsoft.com/dotnet/sdk:10.0.404-noble@sha256:cf3f65c82e25016f002204a1940137934f5a368b4fa7084b6b744b08a4832eff

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential clang-18 lld-18 libclang-rt-18-dev llvm-18-dev libz3-dev z3 \
        openjdk-17-jdk-headless rustc cargo cmake meson ninja-build \
        pkg-config libboost-dev libcurl4-openssl-dev libjson-c-dev libsqlite3-dev libssl-dev zlib1g-dev \
        python3 python3-dev python3-venv nodejs node-typescript \
    && ln -s /usr/bin/clang-18 /usr/local/bin/clang \
    && ln -s /usr/bin/clang++-18 /usr/local/bin/clang++ \
    && ln -s /usr/bin/ld.lld-18 /usr/local/bin/ld.lld \
    && rm -rf /var/lib/apt/lists/*

COPY ci/requirements.txt /tmp/um-ci-requirements.txt
RUN python3 -m venv /opt/um-ci \
    && /opt/um-ci/bin/pip install --no-cache-dir 'setuptools>=75' wheel -r /tmp/um-ci-requirements.txt

ENV PATH=/opt/um-ci/bin:$PATH \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1 \
    DOTNET_GENERATE_ASPNET_CERTIFICATE=false \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /engine
