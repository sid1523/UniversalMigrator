function splitRow(line) {
    let s = line.trim();
    if (s.startsWith("|")) s = s.slice(1);
    if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
    const cells = [];
    let cur = "";
    for (let i = 0; i < s.length; i++) {
        if (s[i] === "\\" && i + 1 < s.length && s[i + 1] === "|") {
            cur += "|";
            i++;
        } else if (s[i] === "|") {
            cells.push(cur.trim());
            cur = "";
        } else {
            cur += s[i];
        }
    }
    cells.push(cur.trim());
    return cells;
}

function parseAlignments(sepCells) {
    return sepCells.map((c) => {
        const left = c.startsWith(":");
        const right = c.endsWith(":");
        if (left && right) return "center";
        if (right) return "right";
        return "left";
    });
}

function formatCell(text, width, align) {
    const pad = Math.max(0, width - text.length);
    if (align === "right") return " ".repeat(pad) + text;
    if (align === "center") {
        const l = Math.floor(pad / 2);
        return " ".repeat(l) + text + " ".repeat(pad - l);
    }
    return text + " ".repeat(pad);
}

const md = [
    "| Name | Score | Tag |",
    "| :--- | ---: | :---: |",
    "| Ada | 100 | a\\|b |",
    "| Bob | 42 | ok |",
];
const header = splitRow(md[0]);
const aligns = parseAlignments(splitRow(md[1]));
const rows = md.slice(2).map(splitRow);
const widths = header.map((h, i) => Math.max(h.length, ...rows.map((r) => (r[i] || "").length)));
console.log(`aligns=${aligns.join(",")}`);
console.log(header.map((h, i) => formatCell(h, widths[i], aligns[i])).join(" | "));
for (const r of rows) {
    console.log(r.map((c, i) => formatCell(c, widths[i], aligns[i])).join(" | "));
}
