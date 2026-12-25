class Stack {
  private items: number[] = [];
  push(n: number): void { this.items.push(n); }
  pop(): number {
    if (this.items.length === 0) throw new Error("empty");
    return this.items.pop()!;
  }
  size(): number { return this.items.length; }
}

function rpn(text: string): number {
  const s = new Stack();
  for (const part of text.split(" ")) {
    if (part === "+") s.push(s.pop() + s.pop());
    else if (part === "*") s.push(s.pop() * s.pop());
    else if (part === "-") { const b = s.pop(); const a = s.pop(); s.push(a - b); }
    else s.push(Number(part));
  }
  return s.pop();
}

for (const t of ["3 4 + 2 *", "5 1 2 + 4 * + 3 -"]) console.log(`${t} = ${rpn(t)}`);
try { rpn("+"); } catch (e) { console.log("failed"); }
