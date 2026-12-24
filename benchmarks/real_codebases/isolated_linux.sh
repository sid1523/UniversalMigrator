#!/bin/bash
# Run pinned workloads offline from a staged copy of the engine and an archive cache.
# Usage: [UM_ISOLATED_DOTNET_SDK=/path/to/sdk] bash isolated_linux.sh ENGINE ARCHIVES {probe,development,holdout,custom} [feedback options]
set -euo pipefail
if [[ ${1:-} == --container ]]; then
    if [[ $# -lt 4 || ! -d $3 || ! -d $4 ]]; then
        printf '%s\n' 'Usage: isolated_linux.sh --container IMAGE ENGINE ARCHIVES [feedback options...]' >&2
        exit 2
    fi
    image=$2
    engine_path=$(realpath "$3")
    archives_path=$(realpath "$4")
    shift 4
    if [[ ! $image =~ ^[a-zA-Z0-9][a-zA-Z0-9_./:@-]{0,255}$ ]]; then
        printf '%s\n' 'Expected a local Docker image reference.' >&2
        exit 2
    fi
    if [[ $engine_path == / || $archives_path == / || $engine_path == *,* || $archives_path == *,* ]]; then
        printf '%s\n' 'Use dedicated mount directories without commas.' >&2
        exit 2
    fi
    exec docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --no-healthcheck --log-driver none --ulimit core=0:0 --ulimit nofile=1024:1024 \
        --security-opt no-new-privileges --user 65534:65534 --pids-limit 256 \
        --memory 4g --memory-swap 4g --cpus 2 --tmpfs /tmp:rw,exec,nosuid,nodev,mode=1777,size=2g \
        --mount "type=bind,src=$engine_path,dst=/engine,readonly,bind-recursive=disabled" \
        --mount "type=bind,src=$archives_path,dst=/archives,readonly,bind-recursive=disabled" \
        -e HOME=/tmp -e DOTNET_CLI_HOME=/tmp -e PYTHONPATH=/engine \
        --entrypoint /bin/bash "$image" -ec '
            XDG_RUNTIME_DIR=$(mktemp -d)
            export XDG_RUNTIME_DIR
            if [[ $# -eq 0 ]]; then
                set -- --compile-discovery --stages-only --jobs 2 \
                    --behavior /engine/benchmarks/real_codebases/discovery-workloads.json
            fi
            python /engine/benchmarks/real_codebases/feedback.py /archives /tmp/results.json "$@" >&2
            cat /tmp/results.json
        ' umig-container "$@"
fi
if [[ ${1:-} != __namespace ]]; then
    if [[ $# -lt 3 || $(id -u) -ne 0 ]]; then
        printf '%s\n' 'Use root for namespace setup and supply an engine snapshot, archive cache and mode.' >&2
        exit 2
    fi
    if [[ ! -d $1 || ! -d $2 ]]; then
        printf '%s\n' 'The engine snapshot and archive cache must be existing directories.' >&2
        exit 2
    fi
    if [[ -n ${UM_ISOLATED_DOTNET_SDK:-} && ! -x $UM_ISOLATED_DOTNET_SDK/dotnet ]]; then
        printf '%s\n' 'The optional managed SDK must contain an executable dotnet host.' >&2
        exit 2
    fi
    scratch=$(mktemp -d)
    trap 'rmdir "$scratch"' EXIT
    timeout -k 10s 12m unshare --mount --pid --fork --kill-child --net \
        /bin/bash "$0" __namespace "$scratch" "$@"
    exit
fi
shift
jail=$1; engine=$2; source=$3; mode=$4; shift 4
mount --make-rprivate /
mount -t tmpfs -o size=1500m,mode=755 tmpfs "$jail"
for part in /usr /bin /sbin /lib /lib64; do
    if [[ -L $part ]]; then ln -s "$(readlink "$part")" "$jail$part"
    elif [[ -d $part ]]; then
        mkdir "$jail$part"
        mount --bind "$part" "$jail$part"
        mount -o remount,bind,ro,nosuid,nodev "$jail$part"
    fi
done
mkdir -p "$jail"/{etc,dev,tmp,proc,engine,scratch/inputs,toolbin}
if [[ -n ${UM_ISOLATED_DOTNET_SDK:-} ]]; then
    mkdir "$jail/dotnet"
    mount --bind "$UM_ISOLATED_DOTNET_SDK" "$jail/dotnet"
    mount -o remount,bind,ro,nosuid,nodev "$jail/dotnet"
    ln -s /dotnet/dotnet "$jail/toolbin/dotnet"
fi
for config in /etc/alternatives /etc/java-17-openjdk; do
    if [[ -d $config ]]; then
        mkdir -p "$jail$config"
        mount --bind "$config" "$jail$config"
        mount -o remount,bind,ro,nosuid,nodev "$jail$config"
    fi
done
java_bin=''
if javac_path=$(command -v javac 2>/dev/null); then
    java_bin=$(dirname "$(readlink -f "$javac_path")")
elif [[ -x /usr/lib/jvm/java-17-openjdk-amd64/bin/java ]]; then
    java_bin=/usr/lib/jvm/java-17-openjdk-amd64/bin
fi
if [[ -n $java_bin && -x $java_bin/java ]]; then
    if [[ $java_bin != /usr/* ]]; then
        jdk_root=$(dirname "$java_bin")
        mkdir -p "$jail/jdk"
        mount --bind "$jdk_root" "$jail/jdk"
        mount -o remount,bind,ro,nosuid,nodev "$jail/jdk"
        java_bin=/jdk/bin
    fi
    for cmd in java javac; do
        prefix=''
        if [[ $cmd == javac ]]; then prefix='-J'; fi
        printf '#!/bin/bash\nexec "%s/%s" %s-Xmx128m %s-XX:CompressedClassSpaceSize=32m %s-XX:ReservedCodeCacheSize=32m %s-XX:+UseSerialGC "$@"\n' \
            "$java_bin" "$cmd" "$prefix" "$prefix" "$prefix" "$prefix" > "$jail/toolbin/$cmd"
        chmod 755 "$jail/toolbin/$cmd"
    done
fi
chmod 1777 "$jail/tmp" "$jail/scratch"
mount --bind "$engine" "$jail/engine"
mount -o remount,bind,ro,nosuid,nodev "$jail/engine"
mount --bind "$source" "$jail/scratch/inputs"
mount -o remount,bind,ro,nosuid,nodev "$jail/scratch/inputs"
for file in /dev/null /dev/urandom /dev/zero; do
    touch "$jail$file"
    mount --bind "$file" "$jail$file"
done
mount -t proc -o nosuid,nodev,noexec proc "$jail/proc"
printf 'nobody:x:65534:65534:nobody:/tmp:/bin/bash\n' > "$jail/etc/passwd"
cd "$jail"
# The .NET runtime reserves address space beyond its bounded managed heap.
if [[ -n ${UM_ISOLATED_DOTNET_SDK:-} ]]; then
    ulimit -v 5000000
else
    ulimit -v 2500000
fi
ulimit -f 262144
ulimit -n 256
ulimit -u 256
case "$mode" in
    probe)
        chroot . /usr/bin/setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs --bounding-set=-all /usr/bin/env -i PATH=/toolbin:/usr/local/bin:/usr/bin:/bin HOME=/tmp \
            /bin/bash -c 'test ! -e /mnt/c && test ! -w /engine && test ! -w /scratch/inputs && grep -E "^(Uid|CapEff|CapBnd|NoNewPrivs):" /proc/self/status && cat /proc/net/route && python3 --version && gcc --version | head -1 && g++ --version | head -1'
        exit
        ;;
    development|development-compat|holdout|holdout-compat|custom)
        ;;
    *)
        printf 'Unsupported mode: %s\n' "$mode" >&2
        exit 2
        ;;
esac
args=()
if [[ $mode == custom ]]; then
    args+=("$@")
else
    args+=(--compile-discovery --stages-only --behavior /engine/benchmarks/real_codebases/discovery-workloads.json --jobs 2)
    if [[ $mode == holdout* ]]; then
        args+=(--manifest /engine/benchmarks/real_codebases/holdout.json)
    fi
    if [[ $mode == *-compat ]]; then
        args+=(--embedded-python)
    fi
fi
set +e
chroot . /usr/bin/setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs --bounding-set=-all /usr/bin/env -i PATH=/toolbin:/usr/local/bin:/usr/bin:/bin HOME=/tmp TMPDIR=/tmp \
    DOTNET_CLI_HOME=/tmp/um-managed DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_EnableDiagnostics=0 DOTNET_NOLOGO=1 \
    DOTNET_GENERATE_ASPNET_CERTIFICATE=false \
    DOTNET_GCHeapHardLimit=0x18000000 DOTNET_PROCESSOR_COUNT=2 MSBUILDDISABLENODEREUSE=1 \
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/engine /usr/bin/python3 /engine/benchmarks/real_codebases/feedback.py /scratch/inputs /tmp/report.json \
    "${args[@]}" >&2
status=$?
set -e
if [[ -f tmp/report.json ]]; then cat tmp/report.json; fi
exit "$status"
