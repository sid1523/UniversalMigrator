import java.util.*;
/** Thread groups, handlers for uncaught exceptions, and interrupts. */
public class Groups {
    static void show(String label, java.util.concurrent.Callable<Object> c) { try { System.out.println(label + " = " + c.call()); } catch (Throwable t) { System.out.println(label + " ! " + t); } }
    public static void main(String[] args) throws Exception {
        Thread m = Thread.currentThread(); ThreadGroup g = m.getThreadGroup();
        show("main", () -> m + " " + g + " " + g.getParent() + " " + g.getParent().getParent() + " " + m.getState() + " " + m.isAlive());
        ThreadGroup own = new ThreadGroup("own"), deep = new ThreadGroup(own, "deep"); own.setMaxPriority(7);
        Object lock = new Object(); boolean[] go = {false};
        Runnable wait = () -> { synchronized (lock) { while (!go[0]) try { lock.wait(); } catch (InterruptedException e) { System.out.println("interrupted " + Thread.currentThread().isInterrupted()); return; } } };
        Thread a = new Thread(own, wait, "a"), b = new Thread(deep, wait, "b"); show("new", () -> a + " " + a.getState() + " " + own.activeCount() + " " + a.getThreadGroup());
        a.start(); b.start(); show("count", () -> own.activeCount() + " " + own.activeGroupCount() + " " + deep.activeCount() + " " + own.parentOf(deep) + deep.parentOf(own));
        Thread[] all = new Thread[5]; show("list", () -> own.enumerate(all) + Arrays.toString(all)); show("flat", () -> own.enumerate(new Thread[5], false)); ThreadGroup[] gs = new ThreadGroup[3]; show("groups", () -> own.enumerate(gs) + Arrays.toString(gs));
        show("daemon", () -> { a.setDaemon(true); return 0; }); show("priority", () -> { a.setPriority(11); return 0; }); show("capped", () -> { a.setPriority(9); return a.getPriority(); });
        show("destroy", () -> { own.destroy(); return 0; }); b.interrupt(); b.join(); synchronized (lock) { go[0] = true; lock.notifyAll(); } a.join();
        show("after", () -> a + " " + a.getState() + " " + a.getThreadGroup() + " " + own.activeCount()); show("destroyed", () -> { own.destroy(); return own.isDestroyed() + " " + deep.isDestroyed(); }); show("dead", () -> new Thread(own, wait));
        Thread d = new Thread(() -> { Thread c = new Thread(() -> { }); System.out.println("child " + c.isDaemon() + " " + c.getPriority()); }); d.setDaemon(true); d.setPriority(3); d.start(); d.join();
        Object held = new Object(); Thread self = new Thread(() -> { Thread.currentThread().interrupt(); synchronized (held) { System.out.println("locked " + Thread.currentThread().isInterrupted()); } try { Thread.sleep(1); System.out.println("slept"); } catch (InterruptedException e) { System.out.println("woken " + Thread.currentThread().isInterrupted() + " " + e.getMessage()); } });
        synchronized (held) { self.start(); Thread.sleep(50); self.interrupt(); } self.join();
        Thread park = new Thread(() -> { java.util.concurrent.locks.LockSupport.park(); System.out.println("unparked " + Thread.interrupted() + Thread.interrupted()); }); park.start(); Thread.sleep(30); park.interrupt(); park.join();
        var pool = java.util.concurrent.Executors.newSingleThreadExecutor(); var slow = pool.submit(() -> { Thread.sleep(60000); return 1; }); Thread get = new Thread(() -> { try { slow.get(); } catch (InterruptedException e) { System.out.println("get interrupted"); } catch (Exception e) { System.out.println(e); } }); get.start(); get.interrupt(); get.join(); pool.shutdownNow(); show("stopped", () -> pool.awaitTermination(20, java.util.concurrent.TimeUnit.SECONDS)); show("ended", () -> { try { return slow.get(); } catch (java.util.concurrent.ExecutionException e) { return e.getCause(); } });
        for (int i = 0; i < 300; i++) { Thread w = new Thread(() -> { try { Thread.sleep(1); } catch (InterruptedException e) { } }); w.start(); w.interrupt(); w.join(); } System.out.println("many"); show("unowned", () -> { Thread.currentThread().interrupt(); try { new Object().wait(); } finally { System.out.println(Thread.interrupted()); } return 0; });
        show("sleep", () -> { Thread.sleep(-1); return 0; }); show("join", () -> { m.join(-1); return 0; }); show("name", () -> new Thread((String) null)); show("rename", () -> { d.setName(null); return 0; });
        Thread x = new Thread(() -> { throw new IllegalStateException("own handler"); }, "x"); x.setUncaughtExceptionHandler((t, e) -> System.out.println(t.getName() + " caught " + e)); x.start(); x.join();
        ThreadGroup special = new ThreadGroup("special") { @Override public void uncaughtException(Thread t, Throwable e) { System.out.println("group " + t.getName() + " " + e); } }; Thread y = new Thread(special, () -> { throw new Error("y"); }, "y"); y.start(); y.join();
        Thread.setDefaultUncaughtExceptionHandler((t, e) -> System.out.println("default " + t.getName() + " " + e)); Thread z = new Thread(() -> Objects.requireNonNull(null), "z"); z.start(); z.join(); show("handler", () -> z.getUncaughtExceptionHandler() == null);
    }
}
