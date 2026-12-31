function step(cells) {
  const out = [];
  for (let r = 0; r < cells.length; r++) {
    const row = [];
    for (let c = 0; c < cells[r].length; c++) {
      let n = 0;
      for (let dr = -1; dr <= 1; dr++)
        for (let dc = -1; dc <= 1; dc++) {
          if (dr === 0 && dc === 0) continue;
          const y = r + dr, x = c + dc;
          if (y >= 0 && y < cells.length && x >= 0 && x < cells[r].length) n += cells[y][x];
        }
      row.push(n === 3 || (n === 2 && cells[r][c] === 1) ? 1 : 0);
    }
    out.push(row);
  }
  return out;
}

let g = [[0, 1, 0, 0], [0, 1, 0, 0], [0, 1, 0, 0], [0, 0, 0, 0]];
for (let i = 0; i < 3; i++) {
  for (const row of g) console.log(row.map((v) => (v === 1 ? "#" : ".")).join(""));
  console.log("--");
  g = step(g);
}
