ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"


def b64_encode(data: bytes) -> str:
    out: list[str] = []
    n = len(data)
    for i in range(0, n, 3):
        chunk = data[i : i + 3]
        b0 = chunk[0]
        b1 = chunk[1] if len(chunk) > 1 else 0
        b2 = chunk[2] if len(chunk) > 2 else 0
        triple = (b0 << 16) | (b1 << 8) | b2
        out.append(ALPHABET[(triple >> 18) & 63])
        out.append(ALPHABET[(triple >> 12) & 63])
        out.append(ALPHABET[(triple >> 6) & 63] if len(chunk) > 1 else "=")
        out.append(ALPHABET[triple & 63] if len(chunk) > 2 else "=")
    return "".join(out)


def b64_decode(text: str) -> bytes:
    clean = text.strip()
    if len(clean) % 4 != 0:
        raise ValueError("invalid base64 length")
    rev = {ch: idx for idx, ch in enumerate(ALPHABET)}
    out = bytearray()
    for i in range(0, len(clean), 4):
        c0, c1, c2, c3 = clean[i], clean[i + 1], clean[i + 2], clean[i + 3]
        v0 = rev[c0]
        v1 = rev[c1]
        v2 = 0 if c2 == "=" else rev[c2]
        v3 = 0 if c3 == "=" else rev[c3]
        triple = (v0 << 18) | (v1 << 12) | (v2 << 6) | v3
        out.append((triple >> 16) & 0xFF)
        if c2 != "=":
            out.append((triple >> 8) & 0xFF)
        if c3 != "=":
            out.append(triple & 0xFF)
    return bytes(out)


def main() -> None:
    vectors = [b"", b"f", b"fo", b"foo", b"foob", b"fooba", b"foobar"]
    for vec in vectors:
        enc = b64_encode(vec)
        dec = b64_decode(enc)
        assert dec == vec
        print(f"{vec.decode('ascii')}->{enc}")


if __name__ == "__main__":
    main()
