#[derive(Clone)]
struct HNode {
    freq: u64,
    left: i32,
    right: i32,
    sym: i32,
}

fn compute_depths(nodes: &[HNode], idx: i32, depth: u64, out: &mut [u64]) {
    let n = &nodes[idx as usize];
    if n.sym >= 0 {
        out[n.sym as usize] = if depth == 0 { 1 } else { depth };
        return;
    }
    if n.left >= 0 {
        compute_depths(nodes, n.left, depth + 1, out);
    }
    if n.right >= 0 {
        compute_depths(nodes, n.right, depth + 1, out);
    }
}

fn huffman_bits(text: &[u8]) -> u64 {
    let mut freqs = [0u64; 256];
    for &b in text {
        freqs[b as usize] += 1;
    }
    let mut nodes: Vec<HNode> = Vec::new();
    let mut active: Vec<i32> = Vec::new();
    for sym in 0..256 {
        if freqs[sym] > 0 {
            let id = nodes.len() as i32;
            nodes.push(HNode { freq: freqs[sym], left: -1, right: -1, sym: sym as i32 });
            active.push(id);
        }
    }
    if active.is_empty() {
        return 0;
    }
    while active.len() > 1 {
        active.sort_by_key(|&id| (nodes[id as usize].freq, id));
        let a = active.remove(0);
        let b = active.remove(0);
        let merged = nodes.len() as i32;
        nodes.push(HNode {
            freq: nodes[a as usize].freq + nodes[b as usize].freq,
            left: a,
            right: b,
            sym: -1,
        });
        active.push(merged);
    }
    let mut lens = [0u64; 256];
    compute_depths(&nodes, active[0], 0, &mut lens);
    let mut total_bits = 0u64;
    for sym in 0..256 {
        total_bits += freqs[sym] * lens[sym];
    }
    total_bits
}

fn main() {
    let s1 = b"abracadabra";
    let s2 = b"the quick brown fox jumps over the lazy dog";
    println!("len1={} bits1={}", s1.len(), huffman_bits(s1));
    println!("len2={} bits2={}", s2.len(), huffman_bits(s2));
}
