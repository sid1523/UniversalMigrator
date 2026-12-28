import java.util.HashMap;
import java.util.Map;

public class LruCache {
    private static class Node {
        int key;
        int val;
        Node prev;
        Node next;

        Node(int key, int val) {
            this.key = key;
            this.val = val;
        }
    }

    private final int capacity;
    private final Map<Integer, Node> map = new HashMap<>();
    private final Node head = new Node(0, 0);
    private final Node tail = new Node(0, 0);
    int hits = 0;
    int misses = 0;
    int evictions = 0;

    public LruCache(int capacity) {
        this.capacity = capacity;
        head.next = tail;
        tail.prev = head;
    }

    private void remove(Node n) {
        n.prev.next = n.next;
        n.next.prev = n.prev;
    }

    private void insertFront(Node n) {
        n.next = head.next;
        n.prev = head;
        head.next.prev = n;
        head.next = n;
    }

    public int get(int key) {
        Node n = map.get(key);
        if (n == null) {
            misses++;
            return -1;
        }
        hits++;
        remove(n);
        insertFront(n);
        return n.val;
    }

    public void put(int key, int val) {
        Node existing = map.get(key);
        if (existing != null) {
            existing.val = val;
            remove(existing);
            insertFront(existing);
            return;
        }
        if (map.size() >= capacity) {
            Node lru = tail.prev;
            remove(lru);
            map.remove(lru.key);
            evictions++;
        }
        Node fresh = new Node(key, val);
        map.put(key, fresh);
        insertFront(fresh);
    }

    public static void main(String[] args) {
        LruCache cache = new LruCache(3);
        cache.put(1, 10);
        cache.put(2, 20);
        cache.put(3, 30);
        System.out.println(cache.get(1));
        cache.put(4, 40);
        System.out.println(cache.get(2));
        System.out.println(cache.get(3));
        cache.put(1, 11);
        cache.put(5, 50);
        System.out.println(cache.get(4));
        System.out.println(cache.get(1));
        System.out.println("hits=" + cache.hits + " misses=" + cache.misses + " evict=" + cache.evictions);
    }
}
