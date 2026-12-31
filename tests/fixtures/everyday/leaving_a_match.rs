fn pick(k: i32) -> i32 { let mut n = 0; match k { 1 => n += 4, 2 | 3 => n -= 1, 4 => return 99, _ => n = 7, } n * 10 }
fn run() -> i32 { let mut t = 0; for i in 0..10 { match i { 2 => continue, 7 => break, 3 => t += 100, _ => t += i } } t }
fn name(k: i32) -> &'static str { match k { 0 => "zero", 1 => return "one", _ => "many" } }
fn main() { for k in 0..6 { println!("{}", pick(k)); } println!("{} {} {} {}", run(), name(0), name(1), name(5)); let mut c = 0; let mut i = 0; while i < 5 { match i { 3 => c += 10, _ => println!("i{}", i), } i += 1; } println!("{}", c); }
