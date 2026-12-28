interface ScheduledEvent {
    id: number;
    time: number;
    interval: number;
    label: string;
    cancelled: boolean;
}

class EventScheduler {
    private nextId: number = 1;
    private now: number = 0;
    private events: ScheduledEvent[] = [];
    public log: string[] = [];

    schedule(delay: number, label: string, interval: number = 0): number {
        const id = this.nextId++;
        this.events.push({
            id,
            time: this.now + delay,
            interval,
            label,
            cancelled: false,
        });
        return id;
    }

    cancel(id: number): boolean {
        for (const ev of this.events) {
            if (ev.id === id && !ev.cancelled) {
                ev.cancelled = true;
                return true;
            }
        }
        return false;
    }

    advanceTo(target: number): number {
        let fired = 0;
        while (true) {
            let bestIdx = -1;
            for (let i = 0; i < this.events.length; i++) {
                const ev = this.events[i];
                if (ev.cancelled || ev.time > target) continue;
                if (
                    bestIdx === -1 ||
                    ev.time < this.events[bestIdx].time ||
                    (ev.time === this.events[bestIdx].time && ev.id < this.events[bestIdx].id)
                ) {
                    bestIdx = i;
                }
            }
            if (bestIdx === -1) break;
            const cur = this.events[bestIdx];
            this.now = cur.time;
            this.log.push(`${cur.time}:${cur.label}`);
            fired++;
            if (cur.interval > 0) {
                cur.time += cur.interval;
            } else {
                cur.cancelled = true;
            }
        }
        this.now = target;
        return fired;
    }
}

const sched = new EventScheduler();
sched.schedule(5, "tick", 10);
const once = sched.schedule(12, "cancelled");
sched.schedule(15, "flush");
sched.cancel(once);
const count = sched.advanceTo(30);
console.log(`fired=${count}`);
console.log(sched.log.join(","));
