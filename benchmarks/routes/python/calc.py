class Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0

    def peek(self) -> str:
        return self.text[self.pos] if self.pos < len(self.text) else ""

    def factor(self) -> int:
        if self.peek() == "(":
            self.pos += 1
            value = self.expression()
            self.pos += 1
            return value
        value = 0
        while self.peek().isdigit():
            value = value * 10 + int(self.peek())
            self.pos += 1
        return value

    def term(self) -> int:
        value = self.factor()
        while self.peek() == "*":
            self.pos += 1
            value *= self.factor()
        return value

    def expression(self) -> int:
        value = self.term()
        while self.peek() in ("+", "-"):
            op = self.peek()
            self.pos += 1
            right = self.term()
            value = value + right if op == "+" else value - right
        return value


def main() -> None:
    for source in ["1+2*3", "(1+2)*3", "10-4-3", "2*(3+4)*5"]:
        print(source, "=", Parser(source).expression())


if __name__ == "__main__":
    main()
