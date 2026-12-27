def b64_encode(text: str) -> str:
    alpha = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    data = text.encode("utf-8")
    out = ""
    i = 0
    n = len(data)
    while i < n:
        b0 = data[i]
        b1 = data[i + 1] if i + 1 < n else 0
        b2 = data[i + 2] if i + 2 < n else 0
        triple = (b0 << 16) | (b1 << 8) | b2
        out += alpha[(triple >> 18) & 63]
        out += alpha[(triple >> 12) & 63]
        out += alpha[(triple >> 6) & 63] if i + 1 < n else "="
        out += alpha[triple & 63] if i + 2 < n else "="
        i += 3
    return out


def b64_decode(encoded: str) -> str:
    alpha = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    if len(encoded) % 4 != 0:
        raise ValueError("bad base64 length")
    raw: list[int] = []
    i = 0
    while i < len(encoded):
        c0 = encoded[i]
        c1 = encoded[i + 1]
        c2 = encoded[i + 2]
        c3 = encoded[i + 3]
        v0 = alpha.find(c0)
        v1 = alpha.find(c1)
        v2 = 0 if c2 == "=" else alpha.find(c2)
        v3 = 0 if c3 == "=" else alpha.find(c3)
        if v0 < 0 or v1 < 0 or v2 < 0 or v3 < 0:
            raise ValueError("bad base64 char")
        triple = (v0 << 18) | (v1 << 12) | (v2 << 6) | v3
        raw.append((triple >> 16) & 255)
        if c2 != "=":
            raw.append((triple >> 8) & 255)
        if c3 != "=":
            raw.append(triple & 255)
        i += 4
    return bytes(raw).decode("utf-8")


def main() -> None:
    samples = ["", "f", "fo", "foo", "foob", "fooba", "foobar", "Universal Migrator!"]
    for s in samples:
        enc = b64_encode(s)
        dec = b64_decode(enc)
        print(f"{s} -> {enc} -> {dec == s}")


main()
