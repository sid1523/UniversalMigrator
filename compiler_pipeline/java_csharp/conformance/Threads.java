import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import java.util.concurrent.locks.*;
class Threads {
    static int shared; static synchronized void inc() { shared++; }
    static class Queue1 { private final LinkedList<Integer> q = new LinkedList<>(); synchronized void put(int i) throws InterruptedException { while (q.size() > 2) wait(); q.add(i); notifyAll(); } synchronized int take() throws InterruptedException { while (q.isEmpty()) wait(); int r = q.removeFirst(); notifyAll(); return r; } }
    public static void main(String[] args) throws Exception {
        Thread[] ts = new Thread[4]; for (int i = 0; i < 4; i++) { ts[i] = new Thread(() -> { for (int k = 0; k < 1000; k++) inc(); }); ts[i].start(); } for (Thread t : ts) t.join(); System.out.println(shared); Queue1 q = new Queue1(); Thread prod = new Thread(() -> { try { for (int i = 1; i <= 50; i++) q.put(i); } catch (InterruptedException e) { } }); prod.start(); int s = 0; for (int i = 0; i < 50; i++) s += q.take(); System.out.println(s);
        AtomicInteger ai = new AtomicInteger(); AtomicLong al = new AtomicLong(5); System.out.println(ai.incrementAndGet() + " " + ai.getAndAdd(4) + " " + ai + " " + al.updateAndGet(x -> x * 3) + " " + ai.compareAndSet(5, 6) + ai.get()); ConcurrentHashMap<String, Integer> ch = new ConcurrentHashMap<>(); for (int i = 0; i < 100; i++) ch.merge("k" + i % 7, i, Integer::sum); System.out.println(ch + " " + ch.size()); ReentrantLock lock = new ReentrantLock(); lock.lock(); try { System.out.println(lock.isHeldByCurrentThread()); } finally { lock.unlock(); }
        ExecutorService ex = Executors.newFixedThreadPool(3); List<Future<Integer>> fs = new ArrayList<>(); for (int i = 0; i < 6; i++) { int k = i; fs.add(ex.submit(() -> k * k)); } int tot = 0; for (Future<Integer> f : fs) tot += f.get(); System.out.println(tot); Future<Integer> bad = ex.submit(() -> { if (true) throw new IllegalStateException("boom"); return 1; }); try { bad.get(); } catch (ExecutionException e) { System.out.println(e.getCause()); } ex.shutdown(); System.out.println(ex.awaitTermination(5, TimeUnit.SECONDS)); CountDownLatch cd = new CountDownLatch(2); new Thread(cd::countDown).start(); new Thread(cd::countDown).start(); cd.await(); System.out.println(cd.getCount()); ThreadLocal<Integer> tl = ThreadLocal.withInitial(() -> 9); System.out.println(tl.get()); CopyOnWriteArrayList<Integer> cw = new CopyOnWriteArrayList<>(List.of(1, 2)); for (int x : cw) cw.add(x); System.out.println(cw);
        BlockingQueue<Integer> bq = new ArrayBlockingQueue<>(2); new Thread(() -> { try { for (int i = 0; i < 5; i++) bq.put(i); } catch (InterruptedException e) { } }).start(); int bs = 0; for (int i = 0; i < 5; i++) bs += bq.take(); System.out.println(bs); Thread it = new Thread(() -> { try { Thread.sleep(10000); } catch (InterruptedException e) { System.out.println("interrupted"); } }); it.start(); it.interrupt(); it.join(); 
        volatiles();
    }
    static volatile int left, right, turn, done; static volatile long ticks; static volatile double share; static volatile boolean ready; static volatile String word = "";
    /** Each thread writes its own mark and then reads the other's: with volatile fields at least one of them sees the other. */
    static void volatiles() throws Exception {
        int missed = 0, rounds = 200000; int[] seen = new int[2];
        Thread other = new Thread(() -> { for (int i = 1; i <= rounds; i++) { while (turn < i) Thread.onSpinWait(); right = i; seen[1] = left; done = i; } });
        other.start(); for (int i = 1; i <= rounds; i++) { turn = i; left = i; seen[0] = right; while (done < i) Thread.onSpinWait(); if (seen[0] < i && seen[1] < i) missed++; } other.join(); System.out.println("missed " + missed); left = right = 1;
        ticks = 5; ticks++; ticks += 1L << 40; share = ticks / 2; share *= 0.5; word += "a" + ticks; word += ready; long was = ticks--; int k = left++ + --right; System.out.println(ticks + " " + share + " " + word + " " + was + " " + k + " " + left + right + (ready = true) + ready);
        Thread waiter = new Thread(() -> { while (ticks != 0) Thread.onSpinWait(); System.out.println("released"); }); waiter.start(); ticks = 0; waiter.join();
    }
}
