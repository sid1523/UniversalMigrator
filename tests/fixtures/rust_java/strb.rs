fn main() {
let mut s=String::new(); for i in 0..3{s.push_str(&i.to_string()); s.push(',');} println!("{} {}",s,s.len()); let t=format!("{}-{}",s,1.5); println!("{}",t); println!("{}",t=="0,1,2,-1.5");
}
