#[derive(Copy, Clone)]
struct Vec2 {
    x: i32,
    y: i32,
}

#[derive(Clone)]
struct Bag {
    label: String,
    items: Vec<i64>,
}

fn mutate_copy(mut p: Vec2) -> Vec2 {
    p.x += 100;
    p.y -= 50;
    p
}

fn mutate_array(mut a: [i32; 4]) -> i32 {
    a[0] = 999;
    a[3] = 888;
    a[0] + a[3]
}

fn bump_bag(b: &mut Bag, v: i64) {
    b.items.push(v);
}

fn main() {
    let p1 = Vec2 { x: 3, y: 7 };
    let mut p2 = p1;
    p2.x = 42;
    let p3 = mutate_copy(p1);
    println!("copy_struct {} {} | {} {} | {} {}", p1.x, p1.y, p2.x, p2.y, p3.x, p3.y);

    let arr1: [i32; 4] = [1, 2, 3, 4];
    let mut arr2 = arr1;
    arr2[1] = 200;
    let fn_sum = mutate_array(arr1);
    println!("copy_arr {} {} | {} {} | {}", arr1[0], arr1[1], arr2[0], arr2[1], fn_sum);

    let b1 = Bag { label: String::from("orig"), items: vec![10, 20] };
    let mut b2 = b1.clone();
    b2.label = String::from("clone");
    bump_bag(&mut b2, 30);
    println!("clone_bag {} {} | {} {}", b1.label, b1.items.len(), b2.label, b2.items.len());
    println!("clone_vals {} {}", b1.items[0], b2.items[2]);

    let moved = b1;
    println!("moved {} {}", moved.label, moved.items.len());
}
