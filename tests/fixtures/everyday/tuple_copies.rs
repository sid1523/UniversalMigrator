struct Holder { at: (i32, i32), all: Vec<(i32, i32)> }

fn moved(mut p: (i32, i32)) -> (i32, i32) {
    p.0 += 100;
    p
}

fn origin() -> (i32, i32) {
    (1, 2)
}

fn main() {
    let v: Vec<(i32, i32)> = vec![(3, 1), (1, 2)];
    let mut w = v.clone();
    w[0].0 = 50;
    println!("{} {}", v[0].0, w[0].0);
    let mut q = v[1];
    q.1 = 9;
    println!("{} {}", v[1].1, q.1);
    let a = origin();
    let b = moved(a);
    println!("{} {}", a.0, b.0);
    let mut h = Holder { at: a, all: vec![a, b] };
    h.at.0 = 7;
    h.all[0].1 = 8;
    println!("{} {} {} {}", a.0, a.1, h.at.0, h.all[0].1);
    let kept = h.at;
    h.at.1 = 70;
    println!("{} {}", kept.1, h.at.1);
}
