def rle(s: str) -> str:
    if len(s) == 0:
        return ""
    out: list[str] = []
    cur = s[0]
    cnt = 1
    for i in range(1, len(s)):
        if s[i] == cur:
            cnt += 1
        else:
            out.append(cur + str(cnt))
            cur = s[i]
            cnt = 1
    out.append(cur + str(cnt))
    return "".join(out)

print(rle("aaabbbccdddda"))
