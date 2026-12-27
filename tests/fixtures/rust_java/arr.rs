fn main() {
let mut a=[0i32;5]; for i in 0..5{a[i]=(i*i) as i32;} let s:i32=a.iter().sum(); println!("{} {}",s,a.len()); let mut b=a; b[1]=100; println!("{} {}",a[1],b[1]); let mut i=0usize; while i<a.len(){a[i]-=1; i+=2;} println!("{} {}",a[0],a[4]);
}
