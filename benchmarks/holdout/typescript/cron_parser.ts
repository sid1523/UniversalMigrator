function parseCronField(field: string, min: number, max: number): number[] {
    const out = new Set<number>();
    for (const part of field.split(",")) {
        const [rangePart, stepPart] = part.split("/");
        const step = stepPart ? parseInt(stepPart, 10) : 1;
        if (!Number.isInteger(step) || step <= 0) {
            throw new Error(`invalid step in ${part}`);
        }
        let lo = min;
        let hi = max;
        if (rangePart !== "*") {
            if (rangePart.includes("-")) {
                const [a, b] = rangePart.split("-");
                lo = parseInt(a, 10);
                hi = parseInt(b, 10);
            } else {
                lo = parseInt(rangePart, 10);
                hi = stepPart ? max : lo;
            }
        }
        if (lo < min || hi > max || lo > hi) {
            throw new Error(`field out of range: ${part}`);
        }
        for (let v = lo; v <= hi; v += step) {
            out.add(v);
        }
    }
    return Array.from(out).sort((a, b) => a - b);
}

interface CronSpec {
    minutes: number[];
    hours: number[];
}

function parseCron(expr: string): CronSpec {
    const parts = expr.trim().split(/\s+/);
    if (parts.length !== 2) {
        throw new Error("expected minute hour");
    }
    return {
        minutes: parseCronField(parts[0], 0, 59),
        hours: parseCronField(parts[1], 0, 23),
    };
}

function nextRuns(spec: CronSpec, startHour: number, startMinute: number, count: number): string[] {
    const results: string[] = [];
    let h = startHour;
    let m = startMinute;
    for (let safety = 0; safety < 2880 && results.length < count; safety++) {
        if (spec.hours.includes(h) && spec.minutes.includes(m)) {
            const hh = h < 10 ? `0${h}` : `${h}`;
            const mm = m < 10 ? `0${m}` : `${m}`;
            results.push(`${hh}:${mm}`);
        }
        m++;
        if (m >= 60) {
            m = 0;
            h = (h + 1) % 24;
        }
    }
    return results;
}

const spec = parseCron("*/15,5 9-11,23");
console.log(`mins=${spec.minutes.length} hrs=${spec.hours.join(",")}`);
console.log(nextRuns(spec, 9, 10, 6).join(" "));
