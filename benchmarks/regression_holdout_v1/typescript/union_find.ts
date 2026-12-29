interface WeightedEdge {
    u: number;
    v: number;
    w: number;
}

class UnionFind {
    private parent: number[];
    private rank: number[];
    public components: number;

    constructor(n: number) {
        this.parent = [];
        this.rank = [];
        for (let i = 0; i < n; i++) {
            this.parent.push(i);
            this.rank.push(0);
        }
        this.components = n;
    }

    find(x: number): number {
        while (this.parent[x] !== x) {
            this.parent[x] = this.parent[this.parent[x]];
            x = this.parent[x];
        }
        return x;
    }

    union(a: number, b: number): boolean {
        let ra = this.find(a);
        let rb = this.find(b);
        if (ra === rb) return false;
        if (this.rank[ra] < this.rank[rb]) {
            const tmp = ra;
            ra = rb;
            rb = tmp;
        }
        this.parent[rb] = ra;
        if (this.rank[ra] === this.rank[rb]) {
            this.rank[ra]++;
        }
        this.components--;
        return true;
    }
}

function kruskal(n: number, edges: WeightedEdge[]): { weight: number; used: number } {
    const sorted = edges.slice().sort((a, b) => a.w - b.w || a.u - b.u || a.v - b.v);
    const uf = new UnionFind(n);
    let weight = 0;
    let used = 0;
    for (const e of sorted) {
        if (uf.union(e.u, e.v)) {
            weight += e.w;
            used++;
            if (uf.components === 1) break;
        }
    }
    return { weight, used };
}

const edges: WeightedEdge[] = [
    { u: 0, v: 1, w: 4 },
    { u: 0, v: 2, w: 3 },
    { u: 1, v: 2, w: 1 },
    { u: 1, v: 3, w: 2 },
    { u: 2, v: 3, w: 4 },
    { u: 3, v: 4, w: 2 },
    { u: 4, v: 5, w: 6 },
    { u: 3, v: 5, w: 5 },
];
const mst = kruskal(6, edges);
console.log(`weight=${mst.weight} used=${mst.used}`);
