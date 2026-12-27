def parse_kv(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        pos = s.find("=")
        if pos < 0:
            raise ValueError(f"missing '=' in: {s}")
        key = s[:pos].strip().lower()
        val = s[pos + 1:].strip()
        if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
            val = val[1:-1]
        out[key] = val
    return out


def parse_csv_row(line: str) -> list[str]:
    fields: list[str] = []
    cur = ""
    in_quotes = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == '"':
            if in_quotes and i + 1 < len(line) and line[i + 1] == '"':
                cur += '"'
                i += 1
            else:
                in_quotes = not in_quotes
        elif ch == "," and not in_quotes:
            fields.append(cur.strip())
            cur = ""
        else:
            cur += ch
        i += 1
    fields.append(cur.strip())
    return fields


def main() -> None:
    cfg = """
    # server config
    HOST = "localhost"
    PORT = 8080
    MODE = prod
    """
    parsed = parse_kv(cfg)
    for k in sorted(parsed):
        print("cfg", k, parsed[k])
    print("port+1", int(parsed["port"]) + 1)

    rows = [
        'alice, "north, west", 42',
        'bob, "say ""hi""", 19',
        "carol, east, 7",
    ]
    total = 0
    for row in rows:
        cols = parse_csv_row(row)
        print("row", cols[0], "|", cols[1], "|", cols[2])
        total += int(cols[2])
    print("sum", total)


main()
