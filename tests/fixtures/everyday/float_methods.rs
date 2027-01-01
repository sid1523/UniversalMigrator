use std::cmp::Ordering;
use std::f64::consts;
fn sign(o: Ordering) -> i32 { match o { Ordering::Less => -1, Ordering::Equal => 0, Ordering::Greater => 1 } }
fn main() {
    let xs = vec![0.0, -0.0, 0.5, -0.5, 1.5, -1.5, 2.5, -2.5, 0.49999999999999994, -0.49999999999999994, 1e15, -1e16, 4503599627370495.5, 9e18, 1e300, 0.1, -7.999999999999999, f64::NAN, f64::INFINITY, f64::NEG_INFINITY, f64::MAX, f64::EPSILON];
    for x in &xs { println!("{} {} {} {} {} {} {}", x, x.floor(), x.ceil(), x.trunc(), x.round(), x.fract(), x.signum()); }
    for x in &xs { println!("{} {} {} {} {}", x.sqrt(), x.is_nan(), x.is_finite(), x.is_infinite(), x.to_radians()); }
    for x in &xs { println!("{:.6} {:.6} {:.6} {:.6}", x.exp(), x.ln(), x.log10(), x.atan()); }
    for x in [0.0, 1.0, -1.0, 0.3, 2.0, f64::NAN] { println!("{:.9} {:.9} {:.9} {:.9} {:.9} {:.9}", x.sin(), x.cos(), x.tan(), x.asin(), x.acos(), x.atan2(0.5)); }
    for x in [0.0, -0.0, 1.0, -1.0, 2.0, -2.0, 0.5, f64::INFINITY, f64::NEG_INFINITY] { for y in [0.0, 1.0, 2.0, 3.0, -1.0, -2.0, 0.5, 1024.0, f64::INFINITY, f64::NEG_INFINITY] { print!("{} ", x.powf(y)); } println!(); }
    println!("{} {} {}", std::f64::consts::PI, consts::E, 2.0 * consts::PI * 3.0);
    let r: f64 = 2.0; let area = consts::PI * r.powi(2); println!("{:.2} {}", area, (area * 100.0).round() / 100.0);
    println!("{} {} {}", 3.7f64 as i32, (10 as f64).sqrt().floor() as usize, (17f64 / 4.0).ceil() as i64);
    println!("{} {} {}", sign(1.cmp(&2)), sign("b".cmp("a")), sign((1, 2).cmp(&(1, 2))));
    let v = vec![3, 1, 2]; let o = v[0].cmp(&v[1]); println!("{:?} {}", o, o == Ordering::Greater);
    println!("{:?} {:?}", v.len().cmp(&3), 5.cmp(&7).reverse());
    match v[2].cmp(&2) { Ordering::Less => println!("small"), Ordering::Greater => println!("big"), Ordering::Equal => println!("same") }
}
