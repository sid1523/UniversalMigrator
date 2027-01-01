fn main() {
    match "x".parse::<i32>() { Ok(n) => println!("{}", n), Err(e) => println!("{:?} {}", e, e) }
    println!("{:?} {:?}", "x".parse::<i32>(), "7".parse::<u8>());
    let r = "".parse::<i32>();
    if let Err(e) = r { println!("{:?}", e); }
}
