target triple = "x86_64-unknown-linux-gnu"
@str = private constant [4 x i8] c"abc\00"
declare i64 @strlen(ptr)
define i64 @fold() { %v = call i64 @strlen(ptr @str)
ret i64 %v }
define i64 @keep() { %v = call i64 @strlen(ptr @str) #0
ret i64 %v }
attributes #0 = { nobuiltin }
