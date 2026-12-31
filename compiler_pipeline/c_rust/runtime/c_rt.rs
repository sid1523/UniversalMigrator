pub mod c_rt {
    //! What C leaves to the programmer, checked: owned blocks, linked nodes and printf.
    use std::collections::HashMap;
    use std::io::Write;
    use std::ops::{Deref, DerefMut, Index, IndexMut};

    #[derive(Clone, Copy, Debug, PartialEq)]
    enum State { Null, Live, Gone }

    /// A malloc'd block with one owner. Using it after free or after its owner changed stops the program.
    #[derive(Debug)]
    pub struct HeapBuf<T> { data: Vec<T>, state: State }

    impl<T> Default for HeapBuf<T> {
        fn default() -> Self { Self::null() }
    }

    impl<T> HeapBuf<T> {
        pub const fn null() -> Self { Self { data: Vec::new(), state: State::Null } }
        pub fn alloc(count: usize, make: impl Fn() -> T) -> Self {
            Self { data: (0..count).map(|_| make()).collect(), state: State::Live }
        }
        /// Offset of the block's first element, or -1 for a null pointer.
        pub fn at(&self) -> isize {
            match self.state {
                State::Null => -1,
                State::Live => 0,
                State::Gone => panic!("heap block used after free or after its owner changed"),
            }
        }
        /// Move the block to another owner.
        pub fn take(&mut self) -> Self {
            let null = self.at() < 0;
            let left = if null { State::Null } else { State::Gone };
            std::mem::replace(self, Self { data: Vec::new(), state: left })
        }
        pub fn resized(mut self, count: usize, make: impl Fn() -> T) -> Self {
            self.at();
            self.data.resize_with(count, make);
            self.state = State::Live;
            self
        }
        pub fn free(&mut self) { drop(self.take()); }
    }

    impl<T> Deref for HeapBuf<T> {
        type Target = Vec<T>;
        fn deref(&self) -> &Vec<T> { &self.data }
    }

    impl<T> DerefMut for HeapBuf<T> {
        fn deref_mut(&mut self) -> &mut Vec<T> { &mut self.data }
    }

    /// Nodes that point to each other. A pointer is a slot number; slots are never reused, so a stale one is noticed.
    #[derive(Debug)]
    pub struct Heap<T> { slots: Vec<Option<T>>, blocks: HashMap<isize, usize> }

    impl<T> Heap<T> {
        pub fn new() -> Self { Self { slots: Vec::new(), blocks: HashMap::new() } }
        pub fn alloc(&mut self, count: usize, make: impl Fn() -> T) -> isize {
            let start = self.slots.len() as isize;
            self.slots.extend((0..count).map(|_| Some(make())));
            self.slots.push(None); // one past the end is not the next block
            self.blocks.insert(start, count);
            start
        }
        pub fn free(&mut self, start: isize) {
            if start == -1 { return; }
            let count = self.blocks.remove(&start).expect("free of something that is not an allocated block");
            for slot in &mut self.slots[start as usize..][..count] { *slot = None; }
        }
    }

    impl<T> Index<isize> for Heap<T> {
        type Output = T;
        fn index(&self, at: isize) -> &T {
            self.slots.get(at as usize).and_then(Option::as_ref).expect("null, freed or out-of-bounds pointer")
        }
    }

    impl<T> IndexMut<isize> for Heap<T> {
        fn index_mut(&mut self, at: isize) -> &mut T {
            self.slots.get_mut(at as usize).and_then(Option::as_mut).expect("null, freed or out-of-bounds pointer")
        }
    }

    pub fn node<T>(at: isize, heap: &Heap<T>) -> &T { &heap[at] }

    /// Offset of a string that lives as long as the program: -1 for a null pointer, which has not even a NUL.
    pub fn text_at(text: &[u8]) -> isize { if text.is_empty() { -1 } else { 0 } }

    pub fn cut(text: &[u8]) -> &[u8] {
        text.split(|&b| b == 0).next().unwrap_or(&[])
    }

    pub fn copied(text: &[u8]) -> HeapBuf<u8> {
        let text = cut(text);
        HeapBuf::alloc(text.len() + 1, || 0u8).filled(text)
    }

    impl HeapBuf<u8> {
        fn filled(mut self, text: &[u8]) -> Self { self.data[..text.len()].copy_from_slice(text); self }
    }

    pub enum Arg<'a> { I(i64), U(u64), F(f64), S(&'a [u8]) }

    fn exponent(value: f64, digits: usize) -> (String, i32) {
        let text = format!("{value:.digits$e}");
        let (mantissa, power) = text.split_once('e').unwrap();
        (mantissa.to_string(), power.parse().unwrap())
    }

    fn scientific(value: f64, digits: usize, alt: bool) -> String {
        let (mantissa, power) = exponent(value, digits);
        let dot = if alt && digits == 0 { "." } else { "" };
        format!("{mantissa}{dot}e{}{:02}", if power < 0 { '-' } else { '+' }, power.abs())
    }

    fn float(value: f64, precision: Option<usize>, conv: u8, alt: bool) -> String {
        if !value.is_finite() { return if value.is_nan() { "nan".into() } else { "inf".into() }; }
        let digits = precision.unwrap_or(6);
        match conv.to_ascii_lowercase() {
            b'f' => format!("{value:.digits$}{}", if alt && digits == 0 { "." } else { "" }),
            b'e' => scientific(value, digits, alt),
            _ => {
                let digits = digits.max(1);
                let power = if value == 0.0 { 0 } else { exponent(value, digits - 1).1 };
                let fixed = power >= -4 && power < digits as i32;
                let text = if fixed {
                    let places = (digits as i32 - 1 - power) as usize;
                    format!("{value:.places$}{}", if alt && places == 0 { "." } else { "" })
                } else {
                    scientific(value, digits - 1, alt)
                };
                if alt { return text; }
                let (number, rest) = match text.find('e') { Some(at) => text.split_at(at), None => (text.as_str(), "") };
                let number = if number.contains('.') { number.trim_end_matches('0').trim_end_matches('.') } else { number };
                format!("{number}{rest}")
            }
        }
    }

    /// printf's formatting; the translator has already matched the arguments with the conversions.
    pub fn format(fmt: &[u8], args: &[Arg]) -> Vec<u8> {
        let mut out = Vec::new();
        let mut args = args.iter();
        let mut at = 0;
        while at < fmt.len() {
            if fmt[at] != b'%' { out.push(fmt[at]); at += 1; continue; }
            at += 1;
            let (mut left, mut zero, mut plus, mut space, mut alt) = (false, false, false, false, false);
            while let Some(flag) = fmt.get(at) {
                match flag { b'-' => left = true, b'0' => zero = true, b'+' => plus = true, b' ' => space = true, b'#' => alt = true, _ => break }
                at += 1;
            }
            let mut number = |at: &mut usize| -> i64 {
                if fmt[*at] == b'*' {
                    *at += 1;
                    return match args.next() { Some(Arg::I(n)) => *n, _ => panic!("printf width") };
                }
                let mut n = 0;
                while fmt[*at].is_ascii_digit() { n = n * 10 + (fmt[*at] - b'0') as i64; *at += 1; }
                n
            };
            let mut width = number(&mut at);
            if width < 0 { left = true; width = -width; }
            let mut precision = None;
            if fmt[at] == b'.' { at += 1; let n = number(&mut at); if n >= 0 { precision = Some(n as usize); } }
            while matches!(fmt[at], b'h' | b'l' | b'z' | b'j' | b't') { at += 1; }
            let conv = fmt[at];
            at += 1;
            if conv == b'%' { out.push(b'%'); continue; }
            let (mut sign, mut body): (&str, Vec<u8>) = ("", Vec::new());
            let mut numeric = true;
            match (args.next().expect("printf argument"), conv) {
                (Arg::S(text), _) => {
                    let limit = precision.unwrap_or(usize::MAX).min(text.len());
                    body.extend_from_slice(cut(&text[..limit]));
                    numeric = false;
                }
                (Arg::I(c), b'c') => { body.push(*c as u8); numeric = false; }
                (Arg::F(value), _) => {
                    sign = if value.is_sign_negative() { "-" } else if plus { "+" } else if space { " " } else { "" };
                    body = float(value.abs(), precision, conv, alt).into_bytes();
                    if conv.is_ascii_uppercase() { body.make_ascii_uppercase(); }
                    if !value.is_finite() { zero = false; }
                }
                (arg, _) => {
                    let (negative, size) = match arg { Arg::I(n) => (*n < 0, n.unsigned_abs()), Arg::U(n) => (false, *n), _ => unreachable!() };
                    let mut text = match conv { b'x' => format!("{size:x}"), b'X' => format!("{size:X}"), b'o' => format!("{size:o}"), _ => size.to_string() };
                    if precision == Some(0) && size == 0 { text.clear(); }
                    if let Some(digits) = precision { zero = false; while text.len() < digits { text.insert(0, '0'); } }
                    if conv == b'd' || conv == b'i' { sign = if negative { "-" } else if plus { "+" } else if space { " " } else { "" }; }
                    if alt && conv == b'o' && !text.starts_with('0') { text.insert(0, '0'); }
                    if alt && size != 0 { sign = match conv { b'x' => "0x", b'X' => "0X", _ => sign }; }
                    body = text.into_bytes();
                }
            }
            let fill = (width as usize).saturating_sub(sign.len() + body.len());
            if !left && !(zero && numeric) { out.resize(out.len() + fill, b' '); }
            out.extend_from_slice(sign.as_bytes());
            if !left && zero && numeric { out.resize(out.len() + fill, b'0'); }
            out.extend_from_slice(&body);
            if left { out.resize(out.len() + fill, b' '); }
        }
        out
    }

    pub fn print(text: &[u8]) -> i32 {
        std::io::stdout().write_all(text).expect("stdout");
        text.len() as i32
    }

    pub fn eprint(text: &[u8]) -> i32 {
        std::io::stdout().flush().expect("stdout");
        std::io::stderr().write_all(text).expect("stderr");
        text.len() as i32
    }

    thread_local! { static ERRNO: std::cell::Cell<i32> = const { std::cell::Cell::new(0) }; }

    pub fn errno() -> i32 { ERRNO.with(|e| e.get()) }
    pub fn set_errno(value: i32) -> i32 { ERRNO.with(|e| e.set(value)); value }

    /// strtol and its family: the value and how many bytes it took. ``wide`` is false where C's long may have 32 bits.
    pub fn integer(text: &[u8], base: i32, signed: bool, wide: bool) -> (u64, usize) {
        let digit = |at: usize| text.get(at).and_then(|&b| (b as char).to_digit(36)).map_or(99, |d| d as i32);
        let mut at = text.iter().take_while(|&&b| matches!(b, 9..=13 | 32)).count();
        let negative = text.get(at) == Some(&b'-');
        if negative || text.get(at) == Some(&b'+') { at += 1; }
        let mut base = base;
        if (base == 0 || base == 16) && text.get(at) == Some(&b'0') && matches!(text.get(at + 1), Some(b'x' | b'X')) && digit(at + 2) < 16 {
            at += 2;
            base = 16;
        } else if base == 0 {
            base = if text.get(at) == Some(&b'0') { 8 } else { 10 };
        }
        assert!((2..=36).contains(&base), "base of a number out of range");
        let start = at;
        let (mut value, mut over) = (0u64, false);
        while digit(at) < base {
            let next = value.checked_mul(base as u64).and_then(|v| v.checked_add(digit(at) as u64));
            over |= next.is_none();
            value = next.unwrap_or(u64::MAX);
            at += 1;
        }
        if at == start { return (0, 0); }
        let limit = if !signed { u64::MAX } else { i64::MAX as u64 + negative as u64 };
        let result = if over || value > limit {
            assert!(wide, "a number that is out of range has another value where long has 32 bits");
            set_errno(34);
            if signed { limit } else { return (u64::MAX, at); }
        } else { value };
        if !wide {
            assert!(signed || !negative || result == 0, "a negated unsigned long depends on the size of long");
            let narrow = if !signed { u32::MAX as u64 } else { i32::MAX as u64 + negative as u64 };
            assert!(result <= narrow, "a number that does not fit in 32 bits depends on the size of long");
        }
        (if negative { result.wrapping_neg() } else { result }, at)
    }

    /// qsort. Where C leaves the order of equal elements open, they keep the order they had.
    pub fn sort<T>(items: &mut [T], mut compare: impl FnMut(&[T], &[T]) -> i32) {
        let mut order: Vec<usize> = (0..items.len()).collect();
        order.sort_by(|&i, &j| compare(&items[i..], &items[j..]).cmp(&0));
        for at in 0..order.len() {   // swap the elements into place: they need not be copyable
            let mut from = order[at];
            while from < at { from = order[from]; }
            items.swap(at, from);
        }
    }

    pub fn search<T>(items: &[T], mut compare: impl FnMut(&[T]) -> i32) -> isize {
        let (mut low, mut high) = (0, items.len());
        while low < high {
            let middle = (low + high) / 2;
            match compare(&items[middle..]) {
                0 => return middle as isize,
                order if order < 0 => high = middle,
                _ => low = middle + 1,
            }
        }
        -1
    }

    pub fn compare_caseless(a: &[u8], b: &[u8], limit: usize) -> i32 {
        for at in 0..limit {
            let (x, y) = (a[at].to_ascii_lowercase(), b[at].to_ascii_lowercase());
            if x != y || x == 0 { return x as i32 - y as i32; }
        }
        0
    }

    pub fn now() -> i64 {
        std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(-1, |d| d.as_secs() as i64)
    }

    pub fn clock() -> i64 {
        static START: std::sync::OnceLock<std::time::Instant> = std::sync::OnceLock::new();
        START.get_or_init(std::time::Instant::now).elapsed().as_micros() as i64
    }
}
