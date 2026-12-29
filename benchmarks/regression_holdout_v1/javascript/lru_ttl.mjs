class TtlLruCache {
    constructor(capacity) {
        this.capacity = capacity;
        this.map = new Map();
        this.hits = 0;
        this.stale = 0;
        this.misses = 0;
        this.evictions = 0;
    }

    set(key, value, now, ttl) {
        if (this.map.has(key)) {
            this.map.delete(key);
        } else if (this.map.size >= this.capacity) {
            const oldest = this.map.keys().next().value;
            this.map.delete(oldest);
            this.evictions++;
        }
        this.map.set(key, { value, expiresAt: now + ttl });
    }

    get(key, now) {
        const entry = this.map.get(key);
        if (!entry) {
            this.misses++;
            return null;
        }
        if (now >= entry.expiresAt) {
            this.map.delete(key);
            this.stale++;
            return null;
        }
        this.map.delete(key);
        this.map.set(key, entry);
        this.hits++;
        return entry.value;
    }
}

const cache = new TtlLruCache(2);
cache.set("a", "1", 0, 10);
cache.set("b", "2", 0, 5);
console.log(cache.get("a", 2));
cache.set("c", "3", 3, 20);
console.log(cache.get("b", 4));
console.log(cache.get("a", 12));
console.log(cache.get("c", 12));
console.log(`hits=${cache.hits} stale=${cache.stale} miss=${cache.misses} evict=${cache.evictions}`);
