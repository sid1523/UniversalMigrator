struct Parser {
    text: Vec<u8>,
    pos: usize,
}

impl Parser {
    fn new(text: &str) -> Self {
        Parser { text: text.bytes().collect(), pos: 0 }
    }

    fn peek(&self) -> u8 {
        *self.text.get(self.pos).unwrap_or(&0)
    }

    fn factor(&mut self) -> i32 {
        if self.peek() == b'(' {
            self.pos += 1;
            let inner = self.expression();
            self.pos += 1;
            return inner;
        }
        let mut value = 0;
        while self.peek().is_ascii_digit() {
            value = value * 10 + (self.peek() - b'0') as i32;
            self.pos += 1;
        }
        value
    }

    fn term(&mut self) -> i32 {
        let mut value = self.factor();
        while self.peek() == b'*' {
            self.pos += 1;
            value *= self.factor();
        }
        value
    }

    fn expression(&mut self) -> i32 {
        let mut value = self.term();
        while self.peek() == b'+' || self.peek() == b'-' {
            let op = self.peek();
            self.pos += 1;
            let right = self.term();
            value = if op == b'+' { value + right } else { value - right };
        }
        value
    }
}

fn main() {
    for source in ["1+2*3", "(1+2)*3", "10-4-3", "2*(3+4)*5"] {
        println!("{} = {}", source, Parser::new(source).expression());
    }
}
