def build_index(docs: list[str]) -> dict[str, list[int]]:
    index: dict[str, list[int]] = {}
    for doc_id, text in enumerate(docs):
        seen: set[str] = set()
        for raw in text.lower().split():
            word = raw.strip(".,!?")
            if word and word not in seen:
                seen.add(word)
                if word not in index:
                    index[word] = []
                index[word].append(doc_id)
    return index


def intersect(a: list[int], b: list[int]) -> list[int]:
    out: list[int] = []
    for x in a:
        if x in b:
            out.append(x)
    return out


def main() -> None:
    docs = [
        "Red fox jumps over the lazy dog.",
        "The dog chased the red ball!",
        "Quick brown fox, lazy cat.",
        "Blue bird and red fish.",
    ]
    idx = build_index(docs)
    counts: dict[str, int] = {}
    for k, v in idx.items():
        counts[k] = len(v)
    print("terms", len(counts))
    print("red", idx.get("red", []))
    print("both", intersect(idx["red"], idx["dog"]))
    backup = counts.copy()
    backup.update({"gold": 1, "red": 99})
    print("setdefault", backup.setdefault("fox", 5), backup.setdefault("wolf", 0))
    removed = backup.pop("cat", -1)
    del backup["bird"]
    print("removed", removed, "bird" in backup, len(backup))
    total_postings = sum(counts.values())
    print("postings", total_postings, counts["the"], counts["red"])
    for word in sorted(idx.keys()):
        if counts[word] >= 2:
            print(word, idx[word])


main()
