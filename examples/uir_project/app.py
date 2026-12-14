from pricing import total as invoice_total


def main() -> None:
    print(invoice_total(3, 1250))
    print(invoice_total(12, 1250))


if __name__ == "__main__":
    main()
