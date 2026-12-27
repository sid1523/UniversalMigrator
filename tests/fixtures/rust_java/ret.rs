fn f(n:u32)->u32{if n<2{return n;} f(n-1)+f(n-2)} fn g(x:i32)->bool{x>0&&x%2==0} fn main(){println!("{} {} {}",f(15),g(4),g(-2)); let k=if g(2){1}else{2}; println!("{}",k);}
