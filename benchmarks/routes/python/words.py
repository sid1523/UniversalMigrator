def count_words(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for word in text.lower().split():
        word = word.strip(".,!?")
        if word:
            counts[word] = counts.get(word, 0) + 1
    return counts


def main() -> None:
    text = "The quick fox. The lazy dog! A quick, quick end?"
    counts = count_words(text)
    for word in sorted(counts):
        print(f"{word}: {counts[word]}")
    print("total", sum(counts.values()))


if __name__ == "__main__":
    main()
