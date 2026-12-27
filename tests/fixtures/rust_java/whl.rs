fn main() {
let mut n=27u64; let mut c=0; while n!=1{n=if n%2==0{n/2}else{3*n+1}; c+=1;} println!("{}",c);
}
