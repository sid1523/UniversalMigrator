function decodeComponent(raw) {
    return decodeURIComponent(raw.replace(/\+/g, "%20"));
}

function parseQuery(qs) {
    const cleaned = qs.startsWith("?") ? qs.slice(1) : qs;
    const out = new Map();
    if (!cleaned) return out;
    for (const pair of cleaned.split("&")) {
        if (!pair) continue;
        const eq = pair.indexOf("=");
        const key = decodeComponent(eq === -1 ? pair : pair.slice(0, eq));
        const val = eq === -1 ? "" : decodeComponent(pair.slice(eq + 1));
        if (!out.has(key)) out.set(key, []);
        out.get(key).push(val);
    }
    return out;
}

function serializeQuery(map) {
    const parts = [];
    for (const [k, vals] of map.entries()) {
        for (const v of vals) {
            parts.push(`${encodeURIComponent(k)}=${encodeURIComponent(v)}`);
        }
    }
    return parts.join("&");
}

const sample = process.argv.length > 2 ? process.argv[2] : "?q=hello+world&tag=a&tag=b&city=M%C3%BCnchen&empty=&flag";
const parsed = parseQuery(sample);
console.log(`keys=${parsed.size}`);
for (const [k, vs] of parsed.entries()) {
    console.log(`${k}=[${vs.join(",")}]`);
}
console.log(`roundtrip=${serializeQuery(parsed)}`);
