use std::collections::BTreeMap;

#[derive(Debug, Clone, PartialEq)]
enum Kind {
    Tool,
    Food { days: u32 },
}

#[derive(Debug, Clone)]
struct Item {
    name: String,
    count: u32,
    price: f64,
    kind: Kind,
}

struct Store {
    items: Vec<Item>,
    index: BTreeMap<String, usize>,
}

impl Store {
    fn new() -> Self {
        Store { items: Vec::new(), index: BTreeMap::new() }
    }

    fn add(&mut self, name: &str, count: u32, price: f64, kind: Kind) {
        if let Some(&at) = self.index.get(name) {
            self.items[at].count += count;
            return;
        }
        self.index.insert(name.to_string(), self.items.len());
        self.items.push(Item { name: name.to_string(), count, price, kind });
    }

    fn take(&mut self, name: &str, count: u32) -> Result<f64, String> {
        let at = match self.index.get(name) {
            Some(&i) => i,
            None => return Err(format!("no {}", name)),
        };
        let item = &mut self.items[at];
        if item.count < count {
            return Err(format!("only {} {}", item.count, item.name));
        }
        item.count -= count;
        Ok(item.price * count as f64)
    }

    fn total(&self) -> f64 {
        self.items.iter().map(|i| i.price * i.count as f64).sum()
    }
}

fn main() {
    let mut s = Store::new();
    s.add("hammer", 3, 12.5, Kind::Tool);
    s.add("apple", 10, 0.25, Kind::Food { days: 7 });
    s.add("hammer", 2, 12.5, Kind::Tool);
    println!("{:.2}", s.total());
    for (name, n) in [("hammer", 4), ("apple", 20), ("nail", 1)] {
        match s.take(name, n) {
            Ok(cost) => println!("took {} for {:.2}", n, cost),
            Err(why) => println!("error: {}", why),
        }
    }
    for item in &s.items {
        let note = match &item.kind {
            Kind::Tool => String::from("tool"),
            Kind::Food { days } => format!("eat in {} days", days),
        };
        println!("{} {} {}", item.name, item.count, note);
    }
}
