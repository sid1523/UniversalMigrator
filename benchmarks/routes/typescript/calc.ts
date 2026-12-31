class Parser {
  private pos = 0;

  constructor(private readonly text: string) {}

  private peek(): string {
    return this.pos < this.text.length ? this.text[this.pos] : "";
  }

  private factor(): number {
    if (this.peek() === "(") {
      this.pos++;
      const inner = this.expression();
      this.pos++;
      return inner;
    }
    let value = 0;
    while (this.peek() >= "0" && this.peek() <= "9") {
      value = value * 10 + Number(this.peek());
      this.pos++;
    }
    return value;
  }

  private term(): number {
    let value = this.factor();
    while (this.peek() === "*") {
      this.pos++;
      value *= this.factor();
    }
    return value;
  }

  expression(): number {
    let value = this.term();
    while (this.peek() === "+" || this.peek() === "-") {
      const op = this.peek();
      this.pos++;
      const right = this.term();
      value = op === "+" ? value + right : value - right;
    }
    return value;
  }
}

for (const source of ["1+2*3", "(1+2)*3", "10-4-3", "2*(3+4)*5"]) {
  console.log(`${source} = ${new Parser(source).expression()}`);
}
