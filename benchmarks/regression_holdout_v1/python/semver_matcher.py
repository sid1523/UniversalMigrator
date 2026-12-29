from dataclasses import dataclass


@dataclass(frozen=True)
class Version:
    major: int
    minor: int
    patch: int
    pre: tuple[str, ...] = ()


def parse_version(raw: str) -> Version:
    s = raw.strip().lstrip("v")
    core, _, pre_part = s.partition("-")
    parts = core.split(".")
    if len(parts) != 3:
        raise ValueError(f"invalid version: {raw}")
    pre = tuple(pre_part.split(".")) if pre_part else ()
    return Version(int(parts[0]), int(parts[1]), int(parts[2]), pre)


def compare_pre(a: tuple[str, ...], b: tuple[str, ...]) -> int:
    if not a and not b:
        return 0
    if not a:
        return 1
    if not b:
        return -1
    for x, y in zip(a, b):
        if x == y:
            continue
        x_num, y_num = x.isdigit(), y.isdigit()
        if x_num and y_num:
            return -1 if int(x) < int(y) else 1
        if x_num != y_num:
            return -1 if x_num else 1
        return -1 if x < y else 1
    return (len(a) > len(b)) - (len(a) < len(b))


def compare_versions(a: Version, b: Version) -> int:
    for xa, xb in ((a.major, b.major), (a.minor, b.minor), (a.patch, b.patch)):
        if xa != xb:
            return -1 if xa < xb else 1
    return compare_pre(a.pre, b.pre)


def matches_caret(ver: Version, target: Version) -> bool:
    if compare_versions(ver, target) < 0:
        return False
    if target.major > 0:
        upper = Version(target.major + 1, 0, 0)
    elif target.minor > 0:
        upper = Version(0, target.minor + 1, 0)
    else:
        upper = Version(0, 0, target.patch + 1)
    return compare_versions(ver, upper) < 0


def main() -> None:
    samples = ["1.0.0-alpha.1", "1.0.0-alpha.2", "1.0.0", "1.2.3", "2.0.0-beta.1", "0.2.5", "0.3.0"]
    versions = [parse_version(s) for s in samples]
    base = parse_version("1.0.0")
    caret_ok = [s for s, v in zip(samples, versions) if matches_caret(v, base)]
    print("caret=" + ",".join(caret_ok))
    print(f"cmp_pre={compare_versions(versions[0], versions[1])},{compare_versions(versions[1], versions[2])}")
    print(f"zero={matches_caret(versions[5], parse_version('0.2.0'))},{matches_caret(versions[6], parse_version('0.2.0'))}")


if __name__ == "__main__":
    main()
