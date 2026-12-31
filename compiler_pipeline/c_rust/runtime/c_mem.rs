pub mod c_mem {
    //! The memory of a C program as one array of bytes, and the C library on top of it. A pointer is an address in it.
    //! No access leaves the array, a null pointer stops the program, and so does freeing what is not a live block.
    use super::c_rt;
    use std::any::Any;
    use std::collections::{BTreeMap, HashMap};
    use std::io::{Read, Seek, SeekFrom, Write};

    pub const BASE: u64 = 4096;
    const STACK: u64 = 16 << 20;
    const FUNCTIONS: u64 = 1 << 40;
    const FILES: u64 = 1 << 41;
    pub const STDIN: u64 = FILES;
    pub const STDOUT: u64 = FILES + 16;
    pub const STDERR: u64 = FILES + 32;

    /// value * 2^power. In steps, because 2^power alone can be infinite or zero when the product is neither.
    pub fn ldexp(value: f64, power: i32) -> f64 {
        let (mut x, mut n) = (value, power);
        let (up, down) = (f64::from_bits(0x7fe0_0000_0000_0000), f64::from_bits(0x0360_0000_0000_0000));
        for _ in 0..2 {
            if n > 1023 { x *= up; n -= 1023; }
            else if n < -1022 { x *= down; n += 969; }
        }
        x * f64::from_bits(((n.clamp(-1022, 1023) + 1023) as u64) << 52)
    }

    /// The result of a math function, with errno set as the C library of this system does.
    pub fn checked(value: f64, args: &[f64]) -> f64 {
        if !cfg!(target_vendor = "apple") && args.iter().all(|a| a.is_finite()) {   // there, the functions of <math.h> leave errno alone
            let vanished = value == 0.0 && args.iter().all(|a| *a != 0.0 && a.abs() > 1.0);
            if value.is_nan() { c_rt::set_errno(33); }
            else if value.is_infinite() && (args.len() == 1 || !cfg!(windows)) || vanished && !cfg!(windows) { c_rt::set_errno(34); }
        }
        value
    }

    enum Stream { Input, Output, Error, Disk(std::fs::File) }

    struct File { stream: Stream, text: bool, buffer: Vec<u8>, at: usize, end: bool, bad: bool }

    impl File {
        fn new(stream: Stream, text: bool) -> Self { Self { stream, text, buffer: Vec::new(), at: 0, end: false, bad: false } }

        fn raw(&mut self) -> i32 {
            if self.at == self.buffer.len() {
                self.buffer.resize(65536, 0);
                self.at = 0;
                let got = match &mut self.stream {
                    Stream::Input => std::io::stdin().read(&mut self.buffer),
                    Stream::Disk(file) => file.read(&mut self.buffer),
                    _ => Err(std::io::ErrorKind::Unsupported.into()),
                };
                self.bad |= got.is_err();
                self.buffer.truncate(got.unwrap_or(0));
                if self.buffer.is_empty() { return -1; }
            }
            self.at += 1;
            self.buffer[self.at - 1] as i32
        }

        fn get(&mut self) -> i32 {
            let byte = self.raw();
            if byte == 13 && self.text && cfg!(windows) {
                let next = self.raw();
                if next == 10 { return 10; }
                if next >= 0 { self.at -= 1; }
            }
            if byte < 0 && !self.bad { self.end = true; }
            byte
        }

        fn unget(&mut self, byte: i32) {
            if byte < 0 { return; }
            if self.at == 0 { self.buffer.insert(0, byte as u8); } else { self.at -= 1; self.buffer[self.at] = byte as u8; }
            self.end = false;
        }

        /// Forget what was read ahead: the next access is a write or a move.
        fn settle(&mut self) {
            let ahead = (self.buffer.len() - self.at) as i64;
            if let (Stream::Disk(file), true) = (&mut self.stream, ahead > 0) { file.seek(SeekFrom::Current(-ahead)).expect("seek"); }
            self.buffer.clear();
            self.at = 0;
        }

        fn put(&mut self, bytes: &[u8]) -> bool {
            self.settle();
            let done = match &mut self.stream {
                Stream::Output => { c_rt::print(bytes); true }
                Stream::Error => { c_rt::eprint(bytes); true }
                Stream::Input => false,
                Stream::Disk(file) if self.text && cfg!(windows) => {
                    let mut out = Vec::with_capacity(bytes.len() + 8);
                    for &b in bytes { if b == 10 { out.push(13); } out.push(b); }
                    file.write_all(&out).is_ok()
                }
                Stream::Disk(file) => file.write_all(bytes).is_ok(),
            };
            self.bad |= !done;
            done
        }
    }

    pub struct Mem {
        data: Vec<u8>,
        sp: u64,
        limit: u64,
        blocks: HashMap<u64, u64>,
        spare: BTreeMap<u64, Vec<u64>>,
        functions: Vec<Box<dyn Any>>,
        files: Vec<Option<File>>,
        random: Vec<u32>,
    }

    macro_rules! access {
        ($($read:ident $write:ident $ty:ty),*) => { $(
            pub fn $read(&self, p: u64) -> $ty {
                const N: usize = std::mem::size_of::<$ty>();
                let at = Self::at(p);
                <$ty>::from_le_bytes(self.data[at..at + N].try_into().unwrap())
            }
            pub fn $write(&mut self, p: u64, value: $ty) {
                const N: usize = std::mem::size_of::<$ty>();
                let at = Self::at(p);
                self.data[at..at + N].copy_from_slice(&value.to_le_bytes());
            }
        )* };
    }

    impl Mem {
        /// Memory with the constants and variables of the program at the start, then the stack, then the heap.
        /// Their size counts the zeros at the end, which the image leaves out.
        pub fn new(image: &[u8], size: u64) -> Self {
            let sp = (BASE + size + 15) & !15;
            let limit = sp + STACK;
            let mut data = vec![0u8; limit as usize];
            data[BASE as usize..BASE as usize + image.len()].copy_from_slice(image);
            let files = [Stream::Input, Stream::Output, Stream::Error].map(|s| Some(File::new(s, true)));
            Self { data, sp, limit, blocks: HashMap::new(), spare: BTreeMap::new(), functions: Vec::new(), files: files.into(), random: Vec::new() }
        }

        /// More constants and variables, of a program that uses this one as a library. They must follow the first ones.
        pub fn extend(&mut self, start: u64, image: &[u8], size: u64) {
            assert!(self.blocks.is_empty(), "the heap is in use");
            if start + size + STACK > self.limit {
                self.limit = (start + size + STACK + 15) & !15;
                self.data.resize(self.limit as usize, 0);
            }
            self.data[start as usize..start as usize + image.len()].copy_from_slice(image);
            self.sp = (start + size + 15) & !15;
        }

        fn at(p: u64) -> usize {
            assert!(p >= BASE, "null pointer");
            p as usize
        }

        access!(r8 w8 i8, ru8 wu8 u8, r16 w16 i16, ru16 wu16 u16, r32 w32 i32, ru32 wu32 u32, r64 w64 i64, ru64 wu64 u64, rf32 wf32 f32, rf64 wf64 f64);

        // -- functions as values ---------------------------------------------------------------------------------------

        pub fn register(&mut self, function: Box<dyn Any>) { self.functions.push(function); }

        pub fn function<F: Copy + 'static>(&self, p: u64) -> F {
            assert!(p != 0, "null function pointer");
            let found = p.checked_sub(FUNCTIONS).filter(|at| at % 16 == 0).and_then(|at| self.functions.get(at as usize / 16));
            *found.expect("not a function pointer").downcast_ref::<F>().expect("function called through a pointer of another type")
        }

        // -- stack -----------------------------------------------------------------------------------------------------

        pub fn enter(&mut self, size: u64) -> u64 {
            let frame = self.sp;
            self.sp += (size + 15) & !15;
            assert!(self.sp <= self.limit, "stack overflow");
            frame
        }

        pub fn leave(&mut self, frame: u64) { self.sp = frame; }

        /// The arguments behind the named ones of a variadic call, eight bytes each.
        pub fn push(&mut self, values: &[u64]) -> u64 {
            let at = self.enter(values.len() as u64 * 8);
            for (i, &v) in values.iter().enumerate() { self.wu64(at + i as u64 * 8, v); }
            at
        }

        pub fn next(&mut self, list: u64) -> u64 {
            let at = self.ru64(list);
            self.wu64(list, at + 8);
            at
        }

        // -- heap ------------------------------------------------------------------------------------------------------

        pub fn malloc(&mut self, size: u64) -> u64 {
            let room = size.max(1).checked_add(15).map_or(u64::MAX, |s| s & !15);
            if room > 1 << 34 { return 0; }
            let p = match self.spare.get_mut(&room).and_then(Vec::pop) {
                Some(p) => p,
                None => {
                    let p = (self.data.len() as u64 + 15) & !15;
                    self.data.resize((p + room) as usize, 0);
                    p
                }
            };
            self.blocks.insert(p, size);
            p
        }

        pub fn calloc(&mut self, count: u64, size: u64) -> u64 {
            let Some(total) = count.checked_mul(size) else { return 0 };
            let p = self.malloc(total);
            if p != 0 { self.memset(p, 0, total); }
            p
        }

        pub fn free(&mut self, p: u64) {
            if p == 0 { return; }
            let size = self.blocks.remove(&p).expect("free of something that is not a live block");
            self.spare.entry((size.max(1) + 15) & !15).or_default().push(p);
        }

        pub fn realloc(&mut self, p: u64, size: u64) -> u64 {
            if p == 0 { return self.malloc(size); }
            let old = *self.blocks.get(&p).expect("realloc of something that is not a live block");
            if (old.max(1) + 15) & !15 == (size.max(1) + 15) & !15 { self.blocks.insert(p, size); return p; }
            let new = self.malloc(size);
            if new == 0 { return 0; }
            self.memcpy(new, p, old.min(size));
            self.free(p);
            new
        }

        // -- bytes and strings -----------------------------------------------------------------------------------------

        pub fn memcpy(&mut self, to: u64, from: u64, n: u64) -> u64 {
            if n > 0 { let (a, b) = (Self::at(to), Self::at(from)); self.data.copy_within(b..b + n as usize, a); }
            to
        }
        pub fn memmove(&mut self, to: u64, from: u64, n: u64) -> u64 { self.memcpy(to, from, n) }
        pub fn memset(&mut self, p: u64, value: i32, n: u64) -> u64 {
            if n > 0 { let at = Self::at(p); self.data[at..at + n as usize].fill(value as u8); }
            p
        }
        pub fn bytes(&self, p: u64, n: u64) -> &[u8] {
            if n == 0 { return &[]; }
            let at = Self::at(p);
            &self.data[at..at + n as usize]
        }
        pub fn store(&mut self, p: u64, bytes: &[u8]) {
            if !bytes.is_empty() { let at = Self::at(p); self.data[at..at + bytes.len()].copy_from_slice(bytes); }
        }
        pub fn text(&self, p: u64) -> &[u8] {
            let rest = &self.data[Self::at(p)..];
            &rest[..rest.iter().position(|&b| b == 0).expect("missing NUL")]
        }
        fn sign(order: std::cmp::Ordering) -> i32 { order as i32 }
        pub fn memcmp(&self, a: u64, b: u64, n: u64) -> i32 { Self::sign(self.bytes(a, n).cmp(self.bytes(b, n))) }
        pub fn memchr(&self, p: u64, value: i32, n: u64) -> u64 {
            if n == 0 { return 0; }
            let at = Self::at(p);
            let end = at.saturating_add(usize::try_from(n).unwrap_or(usize::MAX)).min(self.data.len());
            self.data[at..end].iter().position(|&b| b == value as u8).map_or(0, |k| p + k as u64)
        }
        pub fn strlen(&self, p: u64) -> u64 { self.text(p).len() as u64 }
        pub fn strnlen(&self, p: u64, n: u64) -> u64 { let found = self.memchr(p, 0, n); if found == 0 { n } else { found - p } }
        pub fn strcmp(&self, a: u64, b: u64) -> i32 { Self::sign(self.text(a).cmp(self.text(b))) }
        fn head(&self, p: u64, n: u64) -> &[u8] { let n = self.strnlen(p, n); self.bytes(p, n) }
        pub fn strncmp(&self, a: u64, b: u64, n: u64) -> i32 { Self::sign(self.head(a, n).cmp(self.head(b, n))) }
        pub fn strcasecmp(&self, a: u64, b: u64) -> i32 { Self::sign(self.text(a).to_ascii_lowercase().cmp(&self.text(b).to_ascii_lowercase())) }
        pub fn strncasecmp(&self, a: u64, b: u64, n: u64) -> i32 { Self::sign(self.head(a, n).to_ascii_lowercase().cmp(&self.head(b, n).to_ascii_lowercase())) }
        pub fn strcpy(&mut self, to: u64, from: u64) -> u64 { let n = self.strlen(from) + 1; self.memcpy(to, from, n) }
        pub fn strncpy(&mut self, to: u64, from: u64, n: u64) -> u64 {
            let used = self.strnlen(from, n);
            self.memcpy(to, from, used);
            self.memset(to + used, 0, n - used);
            to
        }
        pub fn strcat(&mut self, to: u64, from: u64) -> u64 { let at = to + self.strlen(to); self.strcpy(at, from); to }
        pub fn strncat(&mut self, to: u64, from: u64, n: u64) -> u64 {
            let (at, used) = (to + self.strlen(to), self.strnlen(from, n));
            self.memcpy(at, from, used);
            self.wu8(at + used, 0);
            to
        }
        pub fn strchr(&self, p: u64, value: i32) -> u64 { let n = self.strlen(p) + 1; self.memchr(p, value, n) }
        pub fn strrchr(&self, p: u64, value: i32) -> u64 {
            self.bytes(p, self.strlen(p) + 1).iter().rposition(|&b| b == value as u8).map_or(0, |k| p + k as u64)
        }
        pub fn strstr(&self, p: u64, wanted: u64) -> u64 {
            let (text, wanted) = (self.text(p), self.text(wanted));
            if wanted.is_empty() { return p; }
            text.windows(wanted.len()).position(|w| w == wanted).map_or(0, |k| p + k as u64)
        }
        pub fn strspn(&self, p: u64, set: u64) -> u64 { let set = self.text(set); self.text(p).iter().take_while(|b| set.contains(b)).count() as u64 }
        pub fn strcspn(&self, p: u64, set: u64) -> u64 { let set = self.text(set); self.text(p).iter().take_while(|b| !set.contains(b)).count() as u64 }
        pub fn strpbrk(&self, p: u64, set: u64) -> u64 { let at = p + self.strcspn(p, set); if self.ru8(at) == 0 { 0 } else { at } }
        pub fn strdup(&mut self, p: u64) -> u64 { let n = self.strlen(p) + 1; let new = self.malloc(n); self.memcpy(new, p, n) }

        // -- numbers ---------------------------------------------------------------------------------------------------

        fn whole(&mut self, p: u64, end: u64, base: i32, signed: bool) -> u64 {
            let (value, used) = c_rt::integer(self.text(p), base, signed, true);
            if end != 0 { self.wu64(end, p + used as u64); }
            value
        }
        pub fn strtoll(&mut self, p: u64, end: u64, base: i32) -> i64 { self.whole(p, end, base, true) as i64 }
        pub fn strtoull(&mut self, p: u64, end: u64, base: i32) -> u64 { self.whole(p, end, base, false) }
        pub fn strtol32(&mut self, p: u64, end: u64, base: i32) -> i32 {
            let value = self.strtoll(p, end, base);
            let kept = value.clamp(i32::MIN as i64, i32::MAX as i64);
            if kept != value { c_rt::set_errno(34); }
            kept as i32
        }
        pub fn strtoul32(&mut self, p: u64, end: u64, base: i32) -> u32 {
            let value = self.strtoull(p, end, base);
            let negative = self.text(p).iter().find(|b| !matches!(b, 9..=13 | 32)) == Some(&b'-');
            let size = if negative { value.wrapping_neg() } else { value };
            if size > u32::MAX as u64 { c_rt::set_errno(34); return u32::MAX; }
            value as u32
        }
        pub fn atoi(&self, p: u64) -> i32 { c_rt::integer(self.text(p), 10, true, true).0 as i64 as i32 }
        pub fn atoll(&self, p: u64) -> i64 { c_rt::integer(self.text(p), 10, true, true).0 as i64 }

        /// How many bytes of a text are a decimal number, and its value.
        fn real(text: &[u8]) -> (f64, usize) {
            let digits = |mut at: usize| { while text.get(at).is_some_and(u8::is_ascii_digit) { at += 1; } at };
            let start = text.iter().take_while(|b| matches!(b, 9..=13 | 32)).count();
            let body = start + matches!(text.get(start), Some(b'-' | b'+')) as usize;
            let negative = text.get(start) == Some(&b'-');
            let rest = text[body..].iter().take(8).map(u8::to_ascii_lowercase).collect::<Vec<_>>();
            for (name, value) in [(&b"infinity"[..], f64::INFINITY), (b"inf", f64::INFINITY), (b"nan", f64::NAN)] {
                if rest.starts_with(name) { return (if negative { -value } else { value }, body + name.len()); }
            }
            let hex = |at: usize| text.get(at).and_then(|b| (*b as char).to_digit(16));
            if rest.starts_with(b"0x") && (hex(body + 2).is_some() || (text.get(body + 2) == Some(&b'.') && hex(body + 3).is_some())) {
                let (mut end, mut bits, mut power, mut point) = (body + 2, 0u64, 0i32, false);
                loop {
                    if let Some(digit) = hex(end) {
                        if bits >> 60 == 0 { bits = bits << 4 | digit as u64; power -= 4 * point as i32; } else { bits |= (digit != 0) as u64; power += 4 * !point as i32; }
                    } else if text.get(end) == Some(&b'.') && !point { point = true; } else { break; }
                    end += 1;
                }
                if matches!(text.get(end), Some(b'p' | b'P')) {
                    let from = end + 1 + matches!(text.get(end + 1), Some(b'-' | b'+')) as usize;
                    if digits(from) > from {
                        let shown = std::str::from_utf8(&text[from..digits(from)]).unwrap().parse::<i32>().unwrap_or(9999).min(9999);
                        power += if text[end + 1] == b'-' { -shown } else { shown };
                        end = digits(from);
                    }
                }
                let half = power / 2;
                let value = if bits == 0 { 0.0 } else { bits as f64 * 2f64.powi(half) * 2f64.powi(power - half) };
                return (if negative { -value } else { value }, end);
            }
            let whole = digits(body);
            let mut end = whole;
            if text.get(end) == Some(&b'.') { end = digits(end + 1); }
            if end - body == 0 || (end - body == 1 && text[body] == b'.') { return (0.0, 0); }
            if matches!(text.get(end), Some(b'e' | b'E')) {
                let power = end + 1 + matches!(text.get(end + 1), Some(b'-' | b'+')) as usize;
                if digits(power) > power { end = digits(power); }
            }
            let value: f64 = std::str::from_utf8(&text[start..end]).unwrap().parse().expect("number");
            (value, end)
        }
        pub fn strtod(&mut self, p: u64, end: u64) -> f64 {
            let (value, used) = Self::real(self.text(p));
            let text = self.bytes(p, used as u64);
            let digits = text.iter().take_while(|b| **b | 32 != b'e').any(|b| (b'1'..=b'9').contains(b));
            if digits && (value.is_infinite() || value.abs() < f64::MIN_POSITIVE) { c_rt::set_errno(34); }
            if end != 0 { self.wu64(end, p + used as u64); }
            value
        }
        pub fn atof(&self, p: u64) -> f64 { Self::real(self.text(p)).0 }

        pub fn srand(&mut self, seed: u32) {
            if cfg!(any(windows, target_vendor = "apple")) { self.random = vec![seed]; return; }
            let mut r = vec![if seed == 0 { 1 } else { seed as i32 } as i64];
            for i in 1..31 { let v = 16807 * r[i - 1] % 2147483647; r.push(if v < 0 { v + 2147483647 } else { v }); }
            self.random = r.iter().map(|&v| v as u32).collect();
            for i in 31..34 { self.random.push(self.random[i - 31]); }
            for _ in 34..344 { self.rand(); }
        }
        pub fn rand(&mut self) -> i32 {
            if self.random.is_empty() { self.srand(1); }
            if cfg!(windows) {
                self.random[0] = self.random[0].wrapping_mul(214013).wrapping_add(2531011);
                return ((self.random[0] >> 16) & 0x7fff) as i32;
            }
            if cfg!(target_vendor = "apple") {
                let x = if self.random[0] == 0 { 123459876 } else { self.random[0] as i64 };
                let next = 16807 * (x % 127773) - 2836 * (x / 127773);
                self.random[0] = (if next < 0 { next + 0x7fff_ffff } else { next }) as u32;
                return (self.random[0] & 0x7fff_ffff) as i32;
            }
            let n = self.random.len();
            let next = self.random[n - 31].wrapping_add(self.random[n - 3]);
            if n > 4096 { self.random.drain(..n - 34); }
            self.random.push(next);
            (next >> 1) as i32
        }
        /// There is only the C locale.
        pub fn setlocale(&self, name: u64, c: u64) -> u64 { if name == 0 || matches!(self.text(name), b"" | b"C" | b"POSIX") { c } else { 0 } }
        pub fn time(&mut self, p: u64) -> i64 { let now = c_rt::now(); if p != 0 { self.w64(p, now); } now }

        // -- order -----------------------------------------------------------------------------------------------------

        pub fn qsort(&mut self, base: u64, count: u64, size: u64, compare: u64) {
            let call: fn(&mut Mem, u64, u64) -> i32 = self.function(compare);
            // Merge sort on a copy, so that the comparison sees whole elements whatever it does.
            let total = count.checked_mul(size).expect("size of an array");
            let frame = self.malloc(total.max(1));
            self.memcpy(frame, base, total);
            let mut order: Vec<u64> = (0..count).map(|i| frame + i * size).collect();
            let mut width = 1;
            while width < order.len() {
                let mut merged = Vec::with_capacity(order.len());
                for pair in order.chunks(2 * width) {
                    let (left, right) = pair.split_at(width.min(pair.len()));
                    let (mut i, mut j) = (0, 0);
                    while i < left.len() && j < right.len() {
                        if call(self, left[i], right[j]) <= 0 { merged.push(left[i]); i += 1; } else { merged.push(right[j]); j += 1; }
                    }
                    merged.extend_from_slice(&left[i..]);
                    merged.extend_from_slice(&right[j..]);
                }
                order = merged;
                width *= 2;
            }
            for (i, &from) in order.iter().enumerate() { self.memcpy(base + i as u64 * size, from, size); }
            self.free(frame);
        }
        pub fn bsearch(&mut self, key: u64, base: u64, count: u64, size: u64, compare: u64) -> u64 {
            let call: fn(&mut Mem, u64, u64) -> i32 = self.function(compare);
            let (mut low, mut high) = (0, count);
            while low < high {
                let middle = (low + high) / 2;
                match call(self, key, base + middle * size) {
                    0 => return base + middle * size,
                    order if order < 0 => high = middle,
                    _ => low = middle + 1,
                }
            }
            0
        }

        // -- output ----------------------------------------------------------------------------------------------------

        /// printf's text. The arguments are read as the format says, each from its eight bytes.
        fn made(&self, format: u64, mut list: u64) -> Vec<u8> {
            let text = self.text(format);
            let mut args = Vec::new();
            let mut at = 0;
            while at < text.len() {
                at += 1;
                if text[at - 1] != b'%' { continue; }
                let mut wide = 0;
                loop {
                    let c = *text.get(at).expect("unfinished printf conversion");
                    at += 1;
                    match c {
                        b'-' | b'+' | b' ' | b'#' | b'.' | b'0'..=b'9' => {}
                        b'*' => { args.push(c_rt::Arg::I(self.r32(list) as i64)); list += 8; }
                        b'h' => wide -= 1,
                        b'l' => wide += 1,
                        b'z' | b'j' | b't' => wide += 2,
                        b'%' => break,
                        _ => {
                            let long = wide >= 2 || (wide == 1 && LONG == 8);
                            args.push(match c {
                                b'd' | b'i' => c_rt::Arg::I(if long { self.r64(list) } else { match wide { -1 => self.r16(list) as i64, -2 => self.r8(list) as i64, _ => self.r32(list) as i64 } }),
                                b'c' => c_rt::Arg::I(self.r8(list) as i64),
                                b'u' | b'x' | b'X' | b'o' => c_rt::Arg::U(if long { self.ru64(list) } else { match wide { -1 => self.ru16(list) as u64, -2 => self.ru8(list) as u64, _ => self.ru32(list) as u64 } }),
                                b'f' | b'F' | b'e' | b'E' | b'g' | b'G' => c_rt::Arg::F(self.rf64(list)),
                                b's' => c_rt::Arg::S(&self.data[Self::at(self.ru64(list))..]),
                                _ => panic!("unsupported printf conversion %{}", c as char),
                            });
                            list += 8;
                            break;
                        }
                    }
                }
            }
            c_rt::format(text, &args)
        }
        pub fn printf(&mut self, format: u64, list: u64) -> i32 { self.fprintf(STDOUT, format, list) }
        pub fn fprintf(&mut self, file: u64, format: u64, list: u64) -> i32 {
            let made = self.made(format, list);
            if self.file(file).put(&made) { made.len() as i32 } else { -1 }
        }
        pub fn sprintf(&mut self, to: u64, format: u64, list: u64) -> i32 { self.snprintf(to, u64::MAX, format, list) }
        pub fn snprintf(&mut self, to: u64, room: u64, format: u64, list: u64) -> i32 {
            let made = self.made(format, list);
            if room > 0 {
                let n = made.len().min((room - 1).min(1 << 40) as usize);
                self.store(to, &made[..n]);
                self.wu8(to + n as u64, 0);
            }
            made.len() as i32
        }
        pub fn perror(&mut self, p: u64) {
            let code = c_rt::errno();
            let known = [(0, "No error"), (2, "No such file or directory"), (13, "Permission denied"), (17, "File exists"), (22, "Invalid argument")];
            let known = known.iter().find(|k| k.0 == code).map_or("Input/output error", |k| if code == 0 && !cfg!(windows) { "Success" } else { k.1 });
            let mut line = if p == 0 { Vec::new() } else { self.text(p).to_vec() };
            if !line.is_empty() { line.extend_from_slice(b": "); }
            line.extend_from_slice(known.as_bytes());
            line.push(10);
            self.file(STDERR).put(&line);
        }
        pub fn putchar(&mut self, value: i32) -> i32 { self.fputc(value, STDOUT) }
        pub fn puts(&mut self, p: u64) -> i32 { let mut line = self.text(p).to_vec(); line.push(10); self.file(STDOUT).put(&line); 0 }

        // -- files -----------------------------------------------------------------------------------------------------

        fn file(&mut self, p: u64) -> &mut File {
            assert!(p != 0, "null file");
            let at = p.checked_sub(FILES).expect("not a file") as usize / 16;
            self.files.get_mut(at).and_then(Option::as_mut).expect("a file that is closed")
        }
        pub fn fopen(&mut self, path: u64, mode: u64) -> u64 {
            let mode = self.text(mode).to_vec();
            let path = String::from_utf8(self.text(path).to_vec()).expect("file name");
            let plus = mode.contains(&b'+');
            let mut how = std::fs::OpenOptions::new();
            match mode.first() {
                Some(b'r') => how.read(true).write(plus),
                Some(b'w') => how.write(true).read(plus).create(true).truncate(true),
                Some(b'a') => how.append(true).read(plus).create(true),
                _ => panic!("mode of a file"),
            };
            let opened = how.open(&path).and_then(|f| if f.metadata()?.is_dir() { Err(std::io::ErrorKind::PermissionDenied.into()) } else { Ok(f) });
            match opened {
                Ok(file) => {
                    self.files.push(Some(File::new(Stream::Disk(file), !mode.contains(&b'b'))));
                    FILES + 16 * (self.files.len() as u64 - 1)
                }
                Err(error) => {
                    c_rt::set_errno(match error.kind() { std::io::ErrorKind::NotFound => 2, std::io::ErrorKind::PermissionDenied => 13, std::io::ErrorKind::AlreadyExists => 17, _ => 5 });
                    0
                }
            }
        }
        pub fn fclose(&mut self, p: u64) -> i32 { let bad = self.fflush(p); self.files[(p - FILES) as usize / 16] = None; bad }
        pub fn fflush(&mut self, p: u64) -> i32 {
            std::io::stdout().flush().expect("stdout");
            if p != 0 { if let Stream::Disk(file) = &mut self.file(p).stream { return -(file.flush().is_err() as i32); } }
            0
        }
        pub fn fgetc(&mut self, p: u64) -> i32 { if p == STDIN { self.fflush(0); } self.file(p).get() }
        pub fn getchar(&mut self) -> i32 { self.fgetc(STDIN) }
        pub fn ungetc(&mut self, value: i32, p: u64) -> i32 { self.file(p).unget(value); value }
        pub fn fputc(&mut self, value: i32, p: u64) -> i32 { if self.file(p).put(&[value as u8]) { value as u8 as i32 } else { -1 } }
        pub fn fputs(&mut self, text: u64, p: u64) -> i32 { let text = self.text(text).to_vec(); if self.file(p).put(&text) { 0 } else { -1 } }
        pub fn fgets(&mut self, to: u64, room: i32, p: u64) -> u64 {
            let mut line = Vec::new();
            while (line.len() as i64) < room as i64 - 1 {
                let byte = self.fgetc(p);
                if byte < 0 { break; }
                line.push(byte as u8);
                if byte == 10 { break; }
            }
            if line.is_empty() && room != 1 { return 0; }
            line.push(0);
            self.store(to, &line);
            to
        }
        pub fn fread(&mut self, to: u64, size: u64, count: u64, p: u64) -> u64 {
            let wanted = size.checked_mul(count).expect("size of a read");
            let mut got = Vec::new();
            while (got.len() as u64) < wanted {
                let byte = self.fgetc(p);
                if byte < 0 { break; }
                got.push(byte as u8);
            }
            self.store(to, &got);
            if size == 0 { 0 } else { got.len() as u64 / size }
        }
        pub fn fwrite(&mut self, from: u64, size: u64, count: u64, p: u64) -> u64 {
            let bytes = self.bytes(from, size.checked_mul(count).expect("size of a write")).to_vec();
            if self.file(p).put(&bytes) && size > 0 { count } else { 0 }
        }
        pub fn fseek(&mut self, p: u64, offset: i64, origin: i32) -> i32 {
            let file = self.file(p);
            file.settle();
            file.end = false;
            let to = match origin { 0 => SeekFrom::Start(offset.max(0) as u64), 1 => SeekFrom::Current(offset), _ => SeekFrom::End(offset) };
            match &mut file.stream { Stream::Disk(disk) if origin != 0 || offset >= 0 => -(disk.seek(to).is_err() as i32), _ => -1 }
        }
        pub fn ftell(&mut self, p: u64) -> i64 {
            let file = self.file(p);
            let ahead = (file.buffer.len() - file.at) as i64;
            match &mut file.stream { Stream::Disk(disk) => disk.stream_position().map_or(-1, |at| at as i64 - ahead), _ => -1 }
        }
        pub fn rewind(&mut self, p: u64) { self.fseek(p, 0, 0); self.file(p).bad = false; }
        pub fn feof(&mut self, p: u64) -> i32 { self.file(p).end as i32 }
        pub fn ferror(&mut self, p: u64) -> i32 { self.file(p).bad as i32 }
        pub fn clearerr(&mut self, p: u64) { let file = self.file(p); file.end = false; file.bad = false; }
        pub fn remove(&mut self, path: u64) -> i32 {
            let path = String::from_utf8(self.text(path).to_vec()).expect("file name");
            match std::fs::remove_file(path) { Ok(()) => 0, Err(_) => { c_rt::set_errno(2); -1 } }
        }

        // -- input by format -------------------------------------------------------------------------------------------

        pub fn sscanf(&mut self, text: u64, format: u64, list: u64) -> i32 {
            let text = self.text(text).to_vec();
            let mut at = 0;
            self.scan(&mut |_, back| {
                if back { at -= 1; return 0; }
                at += 1;
                text.get(at - 1).map_or(-1, |&b| b as i32)
            }, format, list)
        }
        pub fn fscanf(&mut self, p: u64, format: u64, list: u64) -> i32 {
            let mut last = -1;
            self.scan(&mut |m, back| {
                if back { m.file(p).unget(last); return 0; }
                last = m.fgetc(p);
                last
            }, format, list)
        }
        fn scan(&mut self, read: &mut dyn FnMut(&mut Mem, bool) -> i32, format: u64, mut list: u64) -> i32 {
            let format = self.text(format).to_vec();
            let space = |b: i32| matches!(b, 9..=13 | 32);
            let (mut at, mut done, mut any) = (0, 0, false);
            while at < format.len() {
                let c = format[at];
                at += 1;
                if space(c as i32) {
                    while space(read(self, false)) {}
                    read(self, true);
                    continue;
                }
                if c != b'%' || format.get(at) == Some(&b'%') {
                    if c == b'%' { at += 1; while space(read(self, false)) {} read(self, true); }
                    let got = read(self, false);
                    if got != c as i32 { read(self, true); return if got < 0 && !any { -1 } else { done }; }
                    continue;
                }
                let skip = format.get(at) == Some(&b'*');
                at += skip as usize;
                let mut width = 0usize;
                while format[at].is_ascii_digit() { width = width * 10 + (format[at] - b'0') as usize; at += 1; }
                let mut wide = 0;
                while matches!(format[at], b'h' | b'l' | b'z' | b'j' | b't') { wide += match format[at] { b'h' => -1, b'l' => 1, _ => 2 }; at += 1; }
                let conv = format[at];
                at += 1;
                if !matches!(conv, b'c' | b'[' | b'n') {
                    while space(read(self, false)) {}
                    read(self, true);
                }
                let limit = if width > 0 { width } else if conv == b'c' { 1 } else { usize::MAX };
                let mut got: Vec<u8> = Vec::new();
                let mut take = |m: &mut Mem, got: &mut Vec<u8>, accept: &mut dyn FnMut(&[u8], u8) -> bool| -> bool {
                    while got.len() < limit {
                        let b = read(m, false);
                        if b < 0 || !accept(got, b as u8) { read(m, true); return b < 0; }
                        got.push(b as u8);
                    }
                    false
                };
                let ended;
                match conv {
                    b'd' | b'i' | b'u' | b'x' | b'X' | b'o' => {
                        let mut base = match conv { b'x' | b'X' => 16, b'o' => 8, b'i' => 0, _ => 10 };
                        ended = take(self, &mut got, &mut |got, b| {
                            let digits = got.strip_prefix(b"-").or(got.strip_prefix(b"+")).unwrap_or(got);
                            if got.is_empty() && (b == b'-' || b == b'+') { return true; }
                            if digits == b"0" && (b | 32) == b'x' && (base == 16 || base == 0) { base = 16; return true; }
                            if base == 0 && !digits.is_empty() { base = if digits[0] == b'0' { 8 } else { 10 }; }
                            (b as char).is_digit(if base == 0 { 10 } else { base })
                        });
                        let (value, used) = c_rt::integer(&got, match conv { b'x' | b'X' => 16, b'o' => 8, b'i' => 0, _ => 10 }, matches!(conv, b'd' | b'i'), true);
                        if used == 0 { return if ended && got.is_empty() && !any { -1 } else { done }; }
                        any = true;
                        if skip { continue; }
                        let to = self.ru64(list);
                        match wide { -2 => self.wu8(to, value as u8), -1 => self.wu16(to, value as u16), 0 => self.wu32(to, value as u32), 1 if LONG == 4 => self.wu32(to, value as u32), _ => self.wu64(to, value) }
                    }
                    b'f' | b'e' | b'g' | b'E' | b'G' => {
                        ended = take(self, &mut got, &mut |got, b| {
                            let last = got.last().map(|b| b | 32);
                            match b {
                                b'0'..=b'9' => true,
                                b'-' | b'+' => last.is_none() || last == Some(b'e'),
                                b'.' => !got.iter().any(|b| *b == b'.' || b | 32 == b'e'),
                                b'e' | b'E' => got.iter().any(u8::is_ascii_digit) && !got.iter().any(|b| b | 32 == b'e'),
                                _ => false,
                            }
                        });
                        let (value, used) = Self::real(&got);
                        if used != got.len() || used == 0 { return if ended && got.is_empty() && !any { -1 } else { done }; }
                        any = true;
                        if skip { continue; }
                        let to = self.ru64(list);
                        if wide >= 1 { self.wf64(to, value) } else { self.wf32(to, std::str::from_utf8(&got).unwrap().parse().unwrap()) }
                    }
                    b's' | b'c' | b'[' => {
                        let mut set = Vec::new();
                        let mut not = false;
                        if conv == b'[' {
                            if format[at] == b'^' { not = true; at += 1; }
                            let first = at;
                            while format[at] != b']' || at == first {
                                if format[at] == b'-' && at > first && format[at + 1] != b']' { set.extend(format[at - 1]..=format[at + 1]); at += 1; } else { set.push(format[at]); }
                                at += 1;
                            }
                            at += 1;
                        }
                        ended = take(self, &mut got, &mut |_, b| match conv { b's' => !space(b as i32), b'c' => true, _ => set.contains(&b) != not });
                        if got.is_empty() || (conv == b'c' && got.len() < limit) { return if ended && !any { -1 } else { done }; }
                        any = true;
                        if skip { continue; }
                        if conv != b'c' { got.push(0); }
                        let to = self.ru64(list);
                        self.store(to, &got);
                    }
                    _ => panic!("unsupported scanf conversion %{}", conv as char),
                }
                list += 8;
                done += 1;
            }
            done
        }
    }

    /// The arguments of main: their number and where the texts are.
    pub fn arguments(m: &mut Mem) -> (i32, u64) {
        let args: Vec<String> = std::env::args().collect();
        let table = m.malloc(8 * (args.len() as u64 + 1));
        for (i, arg) in args.iter().enumerate() {
            let p = m.malloc(arg.len() as u64 + 1);
            m.store(p, arg.as_bytes());
            m.wu8(p + arg.len() as u64, 0);
            m.wu64(table + 8 * i as u64, p);
        }
        m.wu64(table + 8 * args.len() as u64, 0);
        (args.len() as i32, table)
    }

    /// A main thread with room for deep recursion, as C programs expect.
    pub fn run(main: fn() -> i32) -> ! {
        let done = std::thread::Builder::new().stack_size(512 << 20).spawn(main).expect("thread").join();
        std::io::stdout().flush().expect("stdout");
        std::process::exit(done.unwrap_or(101))
    }
}
