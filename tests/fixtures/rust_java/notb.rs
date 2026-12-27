fn main() {
println!("{} {} {}",!0u8,!5i32,!true); let x:u8=0x0f; let y:u8=!x; println!("{} {} {}",y,!x>>4,(!x) as i32); let w:u16=!0; let u:u32=!1; let l:u64=!0; println!("{} {} {}",w,u,l); let m:u32=0xff; println!("{}",0xf0f0f0f0&!m);
}
