interface Entry { id: number; kind: string; at: number; }

class Log {
  private events: Entry[] = [];
  private next = 1;

  add(kind: string, at: number): number {
    const id = this.next++;
    this.events.push({ id, kind, at });
    return id;
  }

  between(from: number, to: number): Entry[] {
    return this.events.filter((e) => e.at >= from && e.at < to);
  }

  counts(): Map<string, number> {
    const out = new Map<string, number>();
    for (const e of this.events) {
      out.set(e.kind, (out.get(e.kind) ?? 0) + 1);
    }
    return out;
  }
}

const log = new Log();
log.add("open", 3);
log.add("read", 5);
log.add("read", 9);
const last = log.add("close", 12);
console.log(last, log.between(4, 10).length);
for (const [k, n] of log.counts()) console.log(`${k}: ${n}`);
const ids = log.between(0, 100).map((e) => e.id * 2);
console.log(ids.join("-"), ids.reduce((a, b) => a + b, 0));
