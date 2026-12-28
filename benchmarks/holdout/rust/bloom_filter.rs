fn fnv1a(bytes: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325u64;
    for &b in bytes {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3u64);
    }
    h
}

fn splitmix64(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15u64);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9u64);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111ebu64);
    x ^ (x >> 31)
}

struct Bloom {
    bits: Vec<u64>,
    nbits: u64,
    hashes: u64,
}

impl Bloom {
    fn new(words: usize, hashes: u64) -> Self {
        Bloom {
            bits: vec![0u64; words],
            nbits: (words as u64) * 64u64,
            hashes,
        }
    }

    fn insert(&mut self, item: &str) {
        let h1 = fnv1a(item.as_bytes());
        let h2 = splitmix64(h1) | 1u64;
        for i in 0..self.hashes {
            let idx = (h1.wrapping_add(i.wrapping_mul(h2)) % self.nbits) as usize;
            self.bits[idx / 64] |= 1u64 << (idx % 64);
        }
    }

    fn contains(&self, item: &str) -> bool {
        let h1 = fnv1a(item.as_bytes());
        let h2 = splitmix64(h1) | 1u64;
        for i in 0..self.hashes {
            let idx = (h1.wrapping_add(i.wrapping_mul(h2)) % self.nbits) as usize;
            if (self.bits[idx / 64] & (1u64 << (idx % 64))) == 0 {
                return false;
            }
        }
        true
    }

    fn popcount(&self) -> u32 {
        let mut total: u32 = 0;
        for &w in &self.bits {
            total += w.count_ones();
        }
        total
    }
}

fn main() {
    let mut bf = Bloom::new(4, 3);
    let members = ["alpha", "beta", "gamma", "delta", "epsilon"];
    for m in &members {
        bf.insert(m);
    }
    let mut hits = 0;
    for m in &members {
        if bf.contains(m) {
            hits += 1;
        }
    }
    let probes = ["zeta", "eta", "theta", "iota", "kappa", "lambda"];
    let mut fps = 0;
    for p in &probes {
        if bf.contains(p) {
            fps += 1;
        }
    }
    println!("hits={}/{} fps={} bits={}", hits, members.len(), fps, bf.popcount());
}
