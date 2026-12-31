#include <iostream>
#include <vector>
#include <string>
#include <algorithm>
using namespace std;
typedef long long ll;
const int MOD = 1e9 + 7;
int n, memo[50]; vector<int> adj[10]; bool seen[10]; int dx[] = {0, 1, 0, -1};
struct Edge { int u, v, w; bool operator<(const Edge& o) const { return w < o.w; } };
int parent[10]; int find(int x) { return parent[x] == x ? x : parent[x] = find(parent[x]); }
ll power(ll b, ll e) { ll r = 1; b %= MOD; while (e > 0) { if (e & 1) r = r * b % MOD; b = b * b % MOD; e >>= 1; } return r; }
int fib(int k) { if (k < 2) return k; int& r = memo[k]; if (r) return r; return r = fib(k - 1) + fib(k - 2); }
void dfs(int u, string& path) { seen[u] = true; path += char('0' + u); for (int v : adj[u]) if (!seen[v]) dfs(v, path); }
int main() { ios::sync_with_stdio(false); cin.tie(nullptr); int m; cin >> n >> m; vector<Edge> es(m); for (auto& e : es) { cin >> e.u >> e.v >> e.w; adj[e.u].push_back(e.v); adj[e.v].push_back(e.u); } sort(es.begin(), es.end()); for (int i = 0; i < n; i++) parent[i] = i; ll cost = 0; for (auto& [u, v, w] : es) { int a = find(u), b = find(v); if (a != b) { parent[a] = b; cost += w; } } string p; dfs(0, p); cout << cost << ' ' << p << endl; cout << power(3, 1000000) << " " << fib(40) << "\n"; vector<vector<ll>> dp(n + 1, vector<ll>(n + 1, 0)); for (int i = 0; i <= n; i++) dp[i][0] = 1; for (int i = 1; i <= n; i++) for (int j = 1; j <= i; j++) dp[i][j] = (dp[i - 1][j - 1] + dp[i - 1][j]) % MOD; cout << dp[n][n / 2] << "\n"; string t; cin >> t; do { cout << t << " "; } while (next_permutation(t.begin(), t.end())); cout << "\n"; int s = 0; for (int d = 0; d < 4; d++) s += dx[d] * d; cout << s << "\n"; int x; while (cin >> x) cout << x * 2 << ","; cout << "\n"; }
