using System; using System.Text;
class Grid
{
    private readonly bool[,] cells; public int Rows { get; } public int Cols { get; }
    public Grid(string[] rows) { Rows = rows.Length; Cols = rows[0].Length; cells = new bool[Rows, Cols]; for (int r = 0; r < Rows; r++) for (int c = 0; c < Cols; c++) cells[r, c] = rows[r][c] == '#'; }
    private Grid(int r, int c) { Rows = r; Cols = c; cells = new bool[r, c]; }
    public bool this[int r, int c] { get => r >= 0 && c >= 0 && r < Rows && c < Cols && cells[r, c]; set => cells[r, c] = value; }
    int Near(int r, int c) { int n = 0; for (int dr = -1; dr <= 1; dr++) for (int dc = -1; dc <= 1; dc++) if ((dr != 0 || dc != 0) && this[r + dr, c + dc]) n++; return n; }
    public Grid Step() { var g = new Grid(Rows, Cols); for (int r = 0; r < Rows; r++) for (int c = 0; c < Cols; c++) { int n = Near(r, c); g[r, c] = n == 3 || (n == 2 && this[r, c]); } return g; }
    public override string ToString() { var sb = new StringBuilder(); for (int r = 0; r < Rows; r++) { for (int c = 0; c < Cols; c++) sb.Append(this[r, c] ? '#' : '.'); if (r < Rows - 1) sb.Append('\n'); } return sb.ToString(); }
}
class Life { static void Main() { var g = new Grid(new[] { ".....", "..#..", "..#..", "..#..", "....." }); for (int i = 0; i < 3; i++) { Console.WriteLine(g); Console.WriteLine("--"); g = g.Step(); } } }
