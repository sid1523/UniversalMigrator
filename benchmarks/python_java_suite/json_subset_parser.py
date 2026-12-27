def skip_ws(text: str, pos: int) -> int:
    while pos < len(text) and text[pos] in (" ", "\t", "\n", "\r"):
        pos += 1
    return pos


def parse_int_token(text: str, pos: int) -> tuple[int, int]:
    start = pos
    if pos < len(text) and text[pos] == "-":
        pos += 1
    while pos < len(text) and text[pos].isdigit():
        pos += 1
    if pos == start or (pos == start + 1 and text[start] == "-"):
        raise ValueError(f"expected int at {start}")
    return (int(text[start:pos]), pos)


def parse_string_token(text: str, pos: int) -> tuple[str, int]:
    if pos >= len(text) or text[pos] != '"':
        raise ValueError(f"expected quote at {pos}")
    pos += 1
    out = ""
    while pos < len(text):
        ch = text[pos]
        if ch == '"':
            return (out, pos + 1)
        if ch == "\\" and pos + 1 < len(text):
            pos += 1
            nxt = text[pos]
            if nxt == "n":
                out += "\n"
            elif nxt == "t":
                out += "\t"
            else:
                out += nxt
        else:
            out += ch
        pos += 1
    raise ValueError("unterminated string")


def parse_int_list(text: str) -> list[int]:
    pos = skip_ws(text, 0)
    if pos >= len(text) or text[pos] != "[":
        raise ValueError("expected [")
    pos += 1
    items: list[int] = []
    pos = skip_ws(text, pos)
    if pos < len(text) and text[pos] == "]":
        return items
    while True:
        pos = skip_ws(text, pos)
        val, pos = parse_int_token(text, pos)
        items.append(val)
        pos = skip_ws(text, pos)
        if pos < len(text) and text[pos] == ",":
            pos += 1
            continue
        if pos < len(text) and text[pos] == "]":
            return items
        raise ValueError(f"expected , or ] at {pos}")


def main() -> None:
    arr = parse_int_list(" [ 10, -3 , 42, 0 , 99 ] ")
    print("len", len(arr), "sum", sum(arr), "first", arr[0], "last", arr[-1])
    empty = parse_int_list("  [] ")
    print("empty", len(empty))
    s, end = parse_string_token('"hi \\"world\\"!"  tail', 0)
    print("str", s, "end", end)
    try:
        parse_int_list("[1, bad]")
    except ValueError as err:
        print("err", err)


main()
