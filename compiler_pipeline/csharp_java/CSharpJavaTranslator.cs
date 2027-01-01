using System;
using System.Collections.Generic;
using System.IO;
using System.Collections.Immutable;
using System.Linq;
using System.Reflection;
using System.Text;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

/// <summary>
/// Compiler-backed C# -> Java 17 translator using Roslyn CSharpCompilation + SemanticModel.
/// Runs on both cross-platform .NET 8/10 and .NET Framework 4.8 alongside Roslyn assemblies.
/// </summary>
static partial class CSharpJavaTranslator
{
    static readonly HashSet<string> JavaKeywords = new HashSet<string>(new[]
    {
        "abstract", "assert", "boolean", "break", "byte", "case", "catch", "char", "class", "const",
        "continue", "default", "do", "double", "else", "enum", "extends", "final", "finally", "float",
        "for", "goto", "if", "implements", "import", "instanceof", "int", "interface", "long", "native",
        "new", "package", "private", "protected", "public", "return", "short", "static", "strictfp",
        "super", "switch", "synchronized", "this", "throw", "throws", "transient", "try", "void",
        "volatile", "while", "var", "record", "sealed", "permits"
    });

    static string _roslynDir;
    static MetadataReference[] _cachedRefs;
    static SemanticModel _model;
    static Compilation _comp;
    static readonly SortedDictionary<string, string> _traps = new SortedDictionary<string, string>();
    static readonly List<string> _errors = new List<string>();
    static readonly HashSet<INamedTypeSymbol> _userTypes = new HashSet<INamedTypeSymbol>(new ByDefinition());
    static readonly HashSet<INamedTypeSymbol> _structs = new HashSet<INamedTypeSymbol>(new ByDefinition());
    static readonly SortedSet<string> _userNamespaces = new SortedSet<string>();
    static readonly HashSet<ILocalSymbol> _refOutLocals = new HashSet<ILocalSymbol>(SymbolEqualityComparer.Default);
    static readonly Encoding Utf8NoBom = new UTF8Encoding(false);
    static int _tmp;
    static string _caVar;

    static void ResetState()
    {
        _model = null;
        _comp = null;
        _traps.Clear();
        _errors.Clear();
        _userTypes.Clear();
        _structs.Clear();
        _userNamespaces.Clear();
        _refOutLocals.Clear();
        _boxedParams.Clear();
        _places.Clear();
        _hoist = new List<string>();
        _lifted = new List<string>();
        _switchLabel = null;
        _caught = null;
        _tmp = 0;
        _caVar = null;
    }

    static int Main(string[] args)
    {
        _roslynDir = Environment.GetEnvironmentVariable("UMIG_ROSLYN_DIR") ?? AppDomain.CurrentDomain.BaseDirectory;
        var serverMode = false;
        string cfgPath = null;
        for (var i = 0; i < args.Length; i++)
        {
            if (args[i] == "--server")
            {
                serverMode = true;
            }
            else if (args[i] == "--roslyn-dir" && i + 1 < args.Length)
            {
                _roslynDir = args[++i];
            }
            else if (cfgPath == null)
            {
                cfgPath = args[i];
            }
        }
        AppDomain.CurrentDomain.AssemblyResolve += (sender, e) =>
        {
            var shortName = new AssemblyName(e.Name).Name + ".dll";
            var p = Path.Combine(_roslynDir, shortName);
            if (File.Exists(p)) return Assembly.LoadFrom(p);
            var local = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, shortName);
            return File.Exists(local) ? Assembly.LoadFrom(local) : null;
        };
        if (serverMode)
        {
            RunServer();
            return 0;
        }
        if (string.IsNullOrEmpty(cfgPath))
        {
            Console.Error.WriteLine("Usage: CSharpJavaTranslator [--roslyn-dir DIR] (--server | CONFIG_FILE)");
            return 1;
        }
        return Run(File.ReadAllLines(cfgPath, Encoding.UTF8));
    }

    static string JsonStringField(string obj, string field)
    {
        var n = obj.Length;
        var i = 0;
        while (i < n && char.IsWhiteSpace(obj[i])) i++;
        if (i >= n || obj[i] != '{') return null;
        i++;
        while (i < n)
        {
            while (i < n && (char.IsWhiteSpace(obj[i]) || obj[i] == ',')) i++;
            if (i >= n || obj[i] == '}') return null;
            if (obj[i] != '"') return null;
            var key = ReadJsonString(obj, ref i);
            if (key == null) return null;
            while (i < n && char.IsWhiteSpace(obj[i])) i++;
            if (i >= n || obj[i] != ':') return null;
            i++;
            while (i < n && char.IsWhiteSpace(obj[i])) i++;
            if (i >= n) return null;
            if (obj[i] == '"')
            {
                var val = ReadJsonString(obj, ref i);
                if (field == key) return val;
            }
            else
            {
                var depth = 0;
                while (i < n)
                {
                    var ch = obj[i];
                    if (ch == '"')
                    {
                        if (ReadJsonString(obj, ref i) == null) return null;
                        continue;
                    }
                    if (ch == '{' || ch == '[') depth++;
                    else if (ch == '}' || ch == ']')
                    {
                        if (depth == 0) break;
                        depth--;
                    }
                    else if (ch == ',' && depth == 0) break;
                    i++;
                }
            }
        }
        return null;
    }

    static string ReadJsonString(string s, ref int i)
    {
        if (i >= s.Length || s[i] != '"') return null;
        i++;
        var sb = new StringBuilder();
        while (i < s.Length)
        {
            var c = s[i++];
            if (c == '"') return sb.ToString();
            if (c != '\\')
            {
                sb.Append(c);
                continue;
            }
            if (i >= s.Length) return null;
            var esc = s[i++];
            switch (esc)
            {
                case '"': sb.Append('"'); break;
                case '\\': sb.Append('\\'); break;
                case '/': sb.Append('/'); break;
                case 'b': sb.Append('\b'); break;
                case 'f': sb.Append('\f'); break;
                case 'n': sb.Append('\n'); break;
                case 'r': sb.Append('\r'); break;
                case 't': sb.Append('\t'); break;
                case 'u':
                    if (i + 4 > s.Length) return null;
                    sb.Append((char)Convert.ToInt32(s.Substring(i, 4), 16));
                    i += 4;
                    break;
                default: sb.Append(esc); break;
            }
        }
        return null;
    }

    static void RunServer()
    {
        var reader = new StreamReader(Console.OpenStandardInput(), Utf8NoBom);
        var writer = new StreamWriter(Console.OpenStandardOutput(), Utf8NoBom) { AutoFlush = true, NewLine = "\n" };
        Console.SetOut(Console.Error);
        string line;
        while ((line = reader.ReadLine()) != null)
        {
            var trimmed = line.Trim();
            if (trimmed.Length == 0) continue;
            string resp;
            try
            {
                var op = JsonStringField(trimmed, "op");
                if (op == "ping")
                {
                    resp = "{\"ok\":true,\"pid\":" + System.Diagnostics.Process.GetCurrentProcess().Id + "}";
                }
                else if (op == "shutdown")
                {
                    writer.WriteLine("{\"ok\":true}");
                    break;
                }
                else
                {
                    var cfgPath = JsonStringField(trimmed, "config");
                    if (string.IsNullOrWhiteSpace(cfgPath))
                    {
                        resp = "{\"ok\":false,\"rc\":1,\"error\":\"missing config field\"}";
                    }
                    else
                    {
                        var rc = Run(File.ReadAllLines(cfgPath, Encoding.UTF8));
                        resp = "{\"ok\":true,\"rc\":" + rc + "}";
                    }
                }
            }
            catch (Exception ex)
            {
                var msg = ex.GetType().FullName + ": " + ex.Message;
                resp = "{\"ok\":false,\"rc\":1,\"error\":" + Json(msg) + "}";
            }
            writer.WriteLine(resp);
        }
    }

    static string Json(string s)
    {
        var sb = new StringBuilder("\"");
        foreach (var c in s)
        {
            if (c == '"' || c == '\\') sb.Append('\\').Append(c);
            else if (c == '\n') sb.Append("\\n");
            else if (c == '\r') sb.Append("\\r");
            else if (c == '\t') sb.Append("\\t");
            else if (c < 32) sb.AppendFormat("\\u{0:x4}", (int)c);
            else sb.Append(c);
        }
        return sb.Append('"').ToString();
    }

    static string JsonList(IEnumerable<string> items) => "[" + string.Join(", ", items.Select(Json)) + "]";

    static void WriteReport(string outDir, string status, string entryClass, List<string> files, int types, int methods, bool baselineEmitted = false)
    {
        var sb = new StringBuilder("{\n");
        sb.Append("  \"status\": ").Append(Json(status)).Append(",\n");
        sb.Append("  \"runtime_major\": ").Append(Environment.Version.Major).Append(",\n");
        sb.Append("  \"entry_class\": ").Append(entryClass == null ? "null" : Json(entryClass)).Append(",\n");
        sb.Append("  \"baseline_emitted\": ").Append(baselineEmitted ? "true" : "false").Append(",\n");
        if (_refused > 0)   // the refused reason is the lowering's; what it therefore left behind is no news
            _errors.RemoveAll(e => _errors.IndexOf(e) >= _refused && System.Text.RegularExpressions.Regex.IsMatch(e, "unsupported (statement Yield|expression (Await|Query|Anonymous)|async (method|function) |lambda that is async)"));
        sb.Append("  \"errors\": ").Append(JsonList(_errors)).Append(",\n");
        sb.Append("  \"traps\": {");
        var first = true;
        foreach (var kv in _traps)
        {
            sb.Append(first ? "\n" : ",\n").Append("    ").Append(Json(kv.Key)).Append(": ").Append(Json(kv.Value));
            first = false;
        }
        sb.Append(first ? "},\n" : "\n  },\n");
        sb.Append("  \"files\": ").Append(JsonList(files)).Append(",\n");
        sb.Append("  \"counts\": {\"types\": ").Append(types).Append(", \"methods\": ").Append(methods).Append("}\n");
        sb.Append("}\n");
        File.WriteAllText(Path.Combine(outDir, "report.json"), sb.ToString(), Utf8NoBom);
    }

    static MetadataReference[] GetDefaultRefs()
    {
        if (_cachedRefs != null) return _cachedRefs;
        var refs = new List<MetadataReference>();
#if NETFRAMEWORK
        var fxDir = Path.GetDirectoryName(typeof(object).Assembly.Location);
        refs.Add(MetadataReference.CreateFromFile(typeof(object).Assembly.Location));
        refs.Add(MetadataReference.CreateFromFile(typeof(System.Linq.Enumerable).Assembly.Location));
        refs.Add(MetadataReference.CreateFromFile(typeof(Uri).Assembly.Location));
        foreach (var extra in new[] { "System.Numerics.dll", "Microsoft.CSharp.dll", "netstandard.dll" })
        {
            var p = Path.Combine(fxDir, extra);
            if (File.Exists(p)) refs.Add(MetadataReference.CreateFromFile(p));
        }
#else
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var tpa = AppContext.GetData("TRUSTED_PLATFORM_ASSEMBLIES") as string;
        if (!string.IsNullOrEmpty(tpa))
        {
            foreach (var p in tpa.Split(Path.PathSeparator))
            {
                var file = Path.GetFileName(p);
                if (file.StartsWith("Microsoft.CodeAnalysis", StringComparison.OrdinalIgnoreCase)) continue;
                if (File.Exists(p) && seen.Add(file)) refs.Add(MetadataReference.CreateFromFile(p));
            }
        }
        else
        {
            var fxDir = Path.GetDirectoryName(typeof(object).Assembly.Location);
            foreach (var p in Directory.GetFiles(fxDir, "*.dll"))
            {
                var file = Path.GetFileName(p);
                if ((file.StartsWith("System.", StringComparison.Ordinal) || file == "netstandard.dll" || file == "Microsoft.CSharp.dll") && seen.Add(file))
                    refs.Add(MetadataReference.CreateFromFile(p));
            }
        }
#endif
        _cachedRefs = refs.ToArray();
        return _cachedRefs;
    }

    static int Run(string[] lines)
    {
        ResetState();
        try
        {
            string outDir = null, mainArg = null, emitBaseline = null, baselineSource = null;
            var sources = new List<string>();
            var implicitUsings = new List<string>();
            var defined = new List<string>();
            foreach (var line in lines)
            {
                var sp = line.IndexOf(' ');
                if (sp < 0) continue;
                var k = line.Substring(0, sp);
                var v = line.Substring(sp + 1);
                if (k == "out") outDir = v;
                else if (k == "main") mainArg = v;
                else if (k == "emit_baseline") emitBaseline = v;
                else if (k == "baseline_source") baselineSource = v;
                else if (k == "source") sources.Add(v);
                else if (k == "implicit_using") implicitUsings.Add(v);
                else if (k == "define") defined.Add(v);
            }
            Directory.CreateDirectory(outDir);

            // C# 14 binds calls on arrays to the methods of spans, which have no counterpart here
            var newest = LanguageVersion.Latest.MapSpecifiedToEffectiveVersion();
            if ((int)newest > 1300) newest = (LanguageVersion)1300;
            var parseOpts = CSharpParseOptions.Default.WithLanguageVersion(newest).WithPreprocessorSymbols(defined);
            var trees = sources.Select(s => CSharpSyntaxTree.ParseText(File.ReadAllText(s, Encoding.UTF8), parseOpts, s)).ToArray();
            if (implicitUsings.Count > 0) trees = trees.Append(ImplicitUsings(implicitUsings, trees, parseOpts)).ToArray();

            var hasMain = mainArg != null || trees.Any(t =>
                t.GetRoot().DescendantNodes().OfType<MethodDeclarationSyntax>().Any(m => m.Identifier.Text == "Main") || ((CompilationUnitSyntax)t.GetRoot()).Members.OfType<GlobalStatementSyntax>().Any());
            var compOpts = new CSharpCompilationOptions(
                hasMain ? OutputKind.ConsoleApplication : OutputKind.DynamicallyLinkedLibrary,
#if NETFRAMEWORK
                platform: Platform.X64,
#endif
                checkOverflow: false);
            var asmName = !string.IsNullOrEmpty(emitBaseline) ? Path.GetFileNameWithoutExtension(emitBaseline) : "migrated";
            var comp = CSharpCompilation.Create(asmName, trees, GetDefaultRefs(), compOpts);

            var diags = comp.GetDiagnostics().Where(d => d.Severity == DiagnosticSeverity.Error).ToList();
            if (diags.Count > 0)
            {
                foreach (var d in diags.Take(40)) _errors.Add(d.ToString());
                WriteReport(outDir, "source_error", null, new List<string>(), 0, 0);
                return 2;
            }
            var written = comp;
            comp = Unshadow(Hold(MergePartials(comp)));
            if (_errors.Count == 0) comp = Lower(comp);
            _refused = _errors.Count;
            trees = comp.SyntaxTrees.ToArray();
            _comp = comp;

            // Collect all user types.
            foreach (var tree in trees)
            {
                var m = comp.GetSemanticModel(tree);
                foreach (var td in tree.GetRoot().DescendantNodes().OfType<BaseTypeDeclarationSyntax>())
                {
                    var sym = m.GetDeclaredSymbol(td) as INamedTypeSymbol;
                    if (sym != null)
                    {
                        _userTypes.Add(sym);
                        if (IsLowered(sym)) continue;
                        if (sym.TypeKind == TypeKind.Struct) _structs.Add(sym);
                        if (sym.ContainingNamespace != null && !sym.ContainingNamespace.IsGlobalNamespace)
                            _userNamespaces.Add(sym.ContainingNamespace.ToDisplayString().ToLowerInvariant());
                    }
                }
            }

            var entry = comp.GetEntryPoint(default);
            string entryClass = entry != null ? entry.ContainingType.Name : mainArg;

            var files = new List<string>();
            var methodCount = 0;
            foreach (var tree in trees)
            {
                if (tree.FilePath == LoweredSpace + ".g.cs") continue;
                _model = comp.GetSemanticModel(tree);
                var root = tree.GetCompilationUnitRoot();
                foreach (var list in root.DescendantNodes().OfType<ArgumentListSyntax>())
                    CheckNamed(list, _model.GetSymbolInfo(list.Parent).Symbol as IMethodSymbol);
                FindBoxed(root);
                if (root.Members.OfType<GlobalStatementSyntax>().Any())
                {
                    var name = SafeId(entry.ContainingType.Name);
                    if (_userTypes.Any(t => t.Name == entry.ContainingType.Name)) _errors.Add("unsupported top-level statements next to a type named " + name);
                    files.Add(name + ".java");
                    File.WriteAllText(Path.Combine(outDir, name + ".java"), EmitFileHeader(null, true) + EmitTopLevel(name, root), Utf8NoBom);
                    methodCount++;
                }
                // Types of every namespace, nested ones too. Java wants one file per top-level type.
                foreach (var td in root.DescendantNodes(n => !(n is BaseTypeDeclarationSyntax)).OfType<BaseTypeDeclarationSyntax>())
                {
                    var sym = (INamedTypeSymbol)_model.GetDeclaredSymbol(td);
                    var name = SafeId(td.Identifier.Text);
                    var pkg = sym.ContainingNamespace.IsGlobalNamespace ? null : sym.ContainingNamespace.ToDisplayString().ToLowerInvariant();
                    var rel = (pkg == null ? "" : pkg.Replace('.', '/') + "/") + name + ".java";
                    if (files.Contains(rel, StringComparer.OrdinalIgnoreCase))
                    {
                        _errors.Add(td.GetLocation() + (sym.DeclaringSyntaxReferences.Length > 1
                            ? ": unsupported partial type " + td.Identifier.Text + " declared in several parts"
                            : ": type " + td.Identifier.Text + " needs the same Java file as another type: " + rel));
                        continue;
                    }
                    var isEntry = entry != null && SymbolEqualityComparer.Default.Equals(entry.ContainingType, sym);
                    if (isEntry && pkg != null) entryClass = pkg + "." + name;
                    var code = EmitFileHeader(pkg, isEntry) + EmitType(td, "", ref methodCount, entry);
                    var target = Path.Combine(outDir, rel.Replace('/', Path.DirectorySeparatorChar));
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    File.WriteAllText(target, code, Utf8NoBom);
                    files.Add(rel);
                }
                foreach (var dd in root.DescendantNodes(n => !(n is BaseTypeDeclarationSyntax)).OfType<DelegateDeclarationSyntax>())
                {
                    var space = _model.GetDeclaredSymbol(dd).ContainingNamespace;
                    var pkg = space.IsGlobalNamespace ? null : space.ToDisplayString().ToLowerInvariant();
                    var rel = (pkg == null ? "" : pkg.Replace('.', '/') + "/") + SafeId(dd.Identifier.Text) + ".java";
                    if (files.Contains(rel, StringComparer.OrdinalIgnoreCase)) _errors.Add(dd.GetLocation() + ": type " + dd.Identifier.Text + " needs the same Java file as another type: " + rel);
                    var target = Path.Combine(outDir, rel.Replace('/', Path.DirectorySeparatorChar));
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    File.WriteAllText(target, EmitFileHeader(pkg, false) + EmitDelegate(dd, ""), Utf8NoBom);
                    files.Add(rel);
                }
            }

            if (_errors.Count > 0)
            {
                WriteReport(outDir, "rejected", null, new List<string>(), _userTypes.Count, methodCount);
                return 1;
            }

            var baselineEmitted = false;
            if (!string.IsNullOrEmpty(emitBaseline) && hasMain)
            {
                try
                {
                    var parentDir = Path.GetDirectoryName(emitBaseline);
                    if (!string.IsNullOrEmpty(parentDir)) Directory.CreateDirectory(parentDir);
                    var original = written;
                    if (baselineSource != null)
                        original = written.AddSyntaxTrees(CSharpSyntaxTree.ParseText(File.ReadAllText(baselineSource, Encoding.UTF8), parseOpts, baselineSource));
                    var emitRes = original.Emit(emitBaseline);
                    baselineEmitted = emitRes.Success && File.Exists(emitBaseline);
                }
                catch
                {
                    baselineEmitted = false;
                }
            }

            WriteReport(outDir, "translated", entryClass, files, _userTypes.Count, methodCount, baselineEmitted);
            return 0;
        }
        finally
        {
            ResetState();
        }
    }

    // What <ImplicitUsings> of the project file adds to every source file.
    static SyntaxTree ImplicitUsings(List<string> names, SyntaxTree[] trees, CSharpParseOptions options)
    {
        var known = CSharpCompilation.Create("usings", trees, GetDefaultRefs());
        var found = names.Where(n => n.Split('.').Aggregate((INamespaceSymbol)known.GlobalNamespace, (space, part) => space?.GetNamespaceMembers().FirstOrDefault(m => m.Name == part)) != null);
        return CSharpSyntaxTree.ParseText(string.Concat(found.Select(n => "global using global::" + n + ";\n")), options, "ImplicitUsings.g.cs", Encoding.UTF8);
    }

    // Java has no partial types: put the parts into the first one, with the usings of their files. Every name must still mean the same.
    static CSharpCompilation MergePartials(CSharpCompilation comp)
    {
        while (true)
        {
            var groups = new Dictionary<INamedTypeSymbol, List<TypeDeclarationSyntax>>(SymbolEqualityComparer.Default);
            var order = new List<INamedTypeSymbol>();
            foreach (var tree in comp.SyntaxTrees)
            {
                var model = comp.GetSemanticModel(tree);
                foreach (var part in tree.GetRoot().DescendantNodes().OfType<TypeDeclarationSyntax>().Where(t => t.Modifiers.Any(SyntaxKind.PartialKeyword)))
                {
                    var sym = (INamedTypeSymbol)model.GetDeclaredSymbol(part);
                    if (sym.DeclaringSyntaxReferences.Length < 2) continue;
                    var outer = false;
                    for (var o = sym.ContainingType; o != null; o = o.ContainingType) outer |= o.DeclaringSyntaxReferences.Length > 1;
                    if (outer) continue;   // in a later round, when the types around it are one
                    if (!groups.TryGetValue(sym, out var parts)) { groups[sym] = parts = new List<TypeDeclarationSyntax>(); order.Add(sym); }
                    parts.Add(part);
                }
            }
            if (order.Count == 0) return comp;

            var before = Meanings(comp);
            var all = order.SelectMany(s => groups[s]).ToLookup(p => p.SyntaxTree);
            var roots = all.ToDictionary(g => g.Key, g => g.Key.GetCompilationUnitRoot().TrackNodes(g));
            foreach (var sym in order)
            {
                var parts = groups[sym];
                var host = parts[0];
                var root = roots[host.SyntaxTree];
                root = root.ReplaceNode(root.GetCurrentNode(host), Joined(comp, parts));
                var have = new HashSet<string>(root.Usings.Select(u => u.WithoutTrivia().NormalizeWhitespace().ToString()));
                foreach (var part in parts.Skip(1).Where(p => p.SyntaxTree != host.SyntaxTree))
                    foreach (var used in part.SyntaxTree.GetRoot().DescendantNodes(n => !(n is BaseTypeDeclarationSyntax)).OfType<UsingDirectiveSyntax>().Where(u => u.GlobalKeyword.IsKind(SyntaxKind.None)))
                    {
                        var plain = used.WithoutTrivia().NormalizeWhitespace();
                        if (have.Add(plain.ToString())) root = root.AddUsings(plain.WithTrailingTrivia(SyntaxFactory.ElasticLineFeed));
                    }
                roots[host.SyntaxTree] = root;
                foreach (var part in parts.Skip(1)) roots[part.SyntaxTree] = roots[part.SyntaxTree].RemoveNode(roots[part.SyntaxTree].GetCurrentNode(part), SyntaxRemoveOptions.KeepNoTrivia);
            }
            foreach (var pair in roots) comp = comp.ReplaceSyntaxTree(pair.Key, CSharpSyntaxTree.ParseText(Undirected(pair.Value).ToFullString(), (CSharpParseOptions)pair.Key.Options, pair.Key.FilePath, Encoding.UTF8));

            var broken = comp.GetDiagnostics().FirstOrDefault(d => d.Severity == DiagnosticSeverity.Error);
            var after = broken == null ? Meanings(comp) : null;
            var changed = after == null ? null : before.Keys.FirstOrDefault(k => !after.TryGetValue(k, out var names) || !names.SequenceEqual(before[k]));
            if (broken != null || changed != null)
            {
                _errors.Add(groups[order[0]][0].GetLocation() + ": unsupported partial type " + order[0].Name + " declared in several parts, whose files do not go into one: " + (broken != null ? broken.GetMessage() : changed + " changes its meaning"));
                return comp;
            }
        }
    }

    // The parser has settled every #if already, and the halves of one can now stand in different files.
    static SyntaxNode Undirected(SyntaxNode root)
        => root.ReplaceTrivia(root.DescendantTrivia().Where(t => t.IsDirective || t.IsKind(SyntaxKind.DisabledTextTrivia) || t.HasStructure), (t, _) => SyntaxFactory.EndOfLine("\n"));

    static TypeDeclarationSyntax Joined(CSharpCompilation comp, List<TypeDeclarationSyntax> parts)
    {
        var host = parts[0];
        var bases = new List<BaseTypeSyntax>();
        foreach (var b in parts.Where(p => p.BaseList != null).SelectMany(p => p.BaseList.Types))
            if (bases.All(x => x.WithoutTrivia().ToString() != b.WithoutTrivia().ToString())) bases.Add(b);
        // Only one part names the base class, and it has to come first.
        bases = bases.OrderBy(b => comp.GetSemanticModel(b.SyntaxTree).GetTypeInfo(b.Type).Type?.TypeKind == TypeKind.Class ? 0 : 1).Select(b => b.WithoutTrivia()).ToList();
        var words = new List<SyntaxToken>();
        foreach (var w in parts.SelectMany(p => p.Modifiers))
            if (!w.IsKind(SyntaxKind.PartialKeyword) && words.All(x => x.Kind() != w.Kind())) words.Add(SyntaxFactory.Token(w.Kind()).WithTrailingTrivia(SyntaxFactory.Space));
        var members = parts.SelectMany(p => p.Members).Where(m => !(m is MethodDeclarationSyntax d && Replaced(comp, d)))
            .Select(m => m is MethodDeclarationSyntax d && (d.Body != null || d.ExpressionBody != null) ? d.WithModifiers(SyntaxFactory.TokenList(d.Modifiers.Where(w => !w.IsKind(SyntaxKind.PartialKeyword)))) : m);
        var joined = host.WithMembers(SyntaxFactory.List(members)).WithModifiers(SyntaxFactory.TokenList(words))
            .WithBaseList(bases.Count == 0 ? null : SyntaxFactory.BaseList(SyntaxFactory.SeparatedList(bases)))
            .WithAttributeLists(SyntaxFactory.List(parts.SelectMany(p => p.AttributeLists)));
        var limited = parts.FirstOrDefault(p => p.ConstraintClauses.Count > 0);
        if (limited != null) joined = joined.WithConstraintClauses(limited.ConstraintClauses);
        var primary = parts.FirstOrDefault(p => p.ParameterList != null);
        if (primary != null) joined = joined.WithParameterList(primary.ParameterList);
        if (joined.OpenBraceToken.IsKind(SyntaxKind.None))   // record R(int X);
            joined = joined.WithSemicolonToken(default).WithOpenBraceToken(SyntaxFactory.Token(SyntaxKind.OpenBraceToken)).WithCloseBraceToken(SyntaxFactory.Token(SyntaxKind.CloseBraceToken));
        return joined.NormalizeWhitespace().WithTriviaFrom(host);
    }

    // The part of a partial method without a body, when another part has it.
    static bool Replaced(CSharpCompilation comp, MethodDeclarationSyntax method)
        => method.Modifiers.Any(SyntaxKind.PartialKeyword) && method.Body == null && method.ExpressionBody == null
            && (comp.GetSemanticModel(method.SyntaxTree).GetDeclaredSymbol(method) as IMethodSymbol)?.PartialImplementationPart != null;

    static Dictionary<string, List<string>> Meanings(CSharpCompilation comp)
    {
        var found = new Dictionary<string, List<string>>();
        foreach (var tree in comp.SyntaxTrees)
        {
            var model = comp.GetSemanticModel(tree);
            foreach (var member in tree.GetRoot().DescendantNodes().OfType<MemberDeclarationSyntax>())
            {
                if (member is BaseTypeDeclarationSyntax || member is BaseNamespaceDeclarationSyntax || member is GlobalStatementSyntax || member is MethodDeclarationSyntax d && Replaced(comp, d)) continue;
                var owner = member.Parent is TypeDeclarationSyntax t ? model.GetDeclaredSymbol(t)?.ToDisplayString() : "";
                var key = owner + " " + (member is BaseFieldDeclarationSyntax f ? string.Join(",", f.Declaration.Variables.Select(v => v.Identifier.Text)) : model.GetDeclaredSymbol(member)?.ToDisplayString());
                if (!found.TryGetValue(key, out var names)) found[key] = names = new List<string>();
                names.AddRange(member.DescendantNodes().OfType<SimpleNameSyntax>().Select(n => model.GetSymbolInfo(n).Symbol?.ToDisplayString() ?? ""));
            }
        }
        return found;
    }

    static string EmitFileHeader(string pkg, bool isEntry)
    {
        var sb = new StringBuilder();
        if (!string.IsNullOrEmpty(pkg)) sb.Append("package ").Append(pkg).Append(";\n");
        sb.Append("import java.util.*;\n");
        sb.Append("import java.util.function.*;\n");
        sb.Append("import static java.lang.Math.*;\n");
        sb.Append("import umig.rt.CsRuntime;\n");
        foreach (var uns in _userNamespaces)
        {
            if (uns != pkg) sb.Append("import ").Append(uns).Append(".*;\n");
        }
        return sb.ToString() + "\n";
    }

    // An explicit method of an interface of the program can be an ordinary public one if nothing else has its name.
    static bool PlainlyPublic(IMethodSymbol method)
    {
        var stands = method.ExplicitInterfaceImplementations[0];
        if (!_userTypes.Contains(stands.ContainingType.OriginalDefinition) && !IsSequence(stands.ContainingType) && !IsEnumerator(stands.ContainingType)) return false;
        for (var t = method.ContainingType; t != null; t = t.BaseType)
            if (t.GetMembers().OfType<IMethodSymbol>().Any(m => !SymbolEqualityComparer.Default.Equals(m, method) && m.Parameters.Length == method.Parameters.Length
                && (m.Name == stands.Name || m.ExplicitInterfaceImplementations.Any(x => x.Name == stands.Name)))) return false;
        return true;
    }

    static bool IsSequence(ITypeSymbol t) => t.OriginalDefinition.SpecialType == SpecialType.System_Collections_Generic_IEnumerable_T;
    static bool IsEnumerator(ITypeSymbol t) => t.OriginalDefinition.SpecialType == SpecialType.System_Collections_Generic_IEnumerator_T
        || t.Name == "Enumerator" && !_userTypes.Contains(t.OriginalDefinition as INamedTypeSymbol) && t.ContainingNamespace?.ToDisplayString() == "System.Collections.Generic";
    /// <summary>``IEnumerator IEnumerable.GetEnumerator()`` and ``object IEnumerator.Current`` next to the typed ones: Java has no use for them.</summary>
    static bool IsUntypedTwin(MemberDeclarationSyntax member)
    {
        var symbol = member is MethodDeclarationSyntax || member is PropertyDeclarationSyntax ? _model.GetDeclaredSymbol(member) : null;
        var stands = symbol is IMethodSymbol m ? m.ExplicitInterfaceImplementations.FirstOrDefault()?.ContainingType : (symbol as IPropertySymbol)?.ExplicitInterfaceImplementations.FirstOrDefault()?.ContainingType;
        return stands != null && stands.ContainingNamespace.ToDisplayString() == "System.Collections" && (stands.Name == "IEnumerable" || stands.Name == "IEnumerator")
            && symbol.ContainingType.AllInterfaces.Any(i => stands.Name == "IEnumerable" ? IsSequence(i) : IsEnumerator(i));
    }

    static string SafeId(string name)
    {
        if (name.StartsWith("@")) name = name.Substring(1);
        return JavaKeywords.Contains(name) || name == "_" ? name + "_" : name;
    }

    // Java has no named arguments. In the declared order they are plain ones; in another order the values would be swapped.
    static void CheckNamed(ArgumentListSyntax list, IMethodSymbol sym)
    {
        if (list == null || sym == null || sym.MethodKind == MethodKind.LocalFunction || _userTypes.Contains(sym.ContainingType)) return;
        for (var i = 0; i < list.Arguments.Count; i++)
        {
            var name = list.Arguments[i].NameColon?.Name.Identifier.ValueText;
            if (name != null && (i >= sym.Parameters.Length || sym.Parameters[i].Name != name))
                _errors.Add(list.Arguments[i].GetLocation() + ": unsupported named argument " + name + " out of the declared order");
        }
    }

    static string EmitSplit(InvocationExpressionSyntax inv, IMethodSymbol sym, string recv, List<string> args)
    {
        string count = "Integer.MAX_VALUE", options = "0";
        var seps = new List<string>();
        var array = false;
        for (var i = 0; i < args.Count; i++)
        {
            var parameter = sym.Parameters[Math.Min(i, sym.Parameters.Length - 1)];
            if (i > 0 && parameter.Type.SpecialType == SpecialType.System_Int32) count = args[i];
            else if (parameter.Type.TypeKind == TypeKind.Enum) options = args[i];
            else
            {
                seps.Add(args[i]);
                var given = _model.GetTypeInfo(inv.ArgumentList.Arguments[i].Expression);
                array |= parameter.Type is IArrayTypeSymbol && (given.Type == null || given.Type is IArrayTypeSymbol);
            }
        }
        var first = sym.Parameters.Length > 0 ? sym.Parameters[0].Type : null;
        var element = first is IArrayTypeSymbol a ? a.ElementType : first;
        var java = element != null && element.SpecialType == SpecialType.System_String ? "String[]" : "char[]";
        return "CsRuntime.strSplit(" + recv + ", " + (array ? "(" + java + ") " + seps[0] : "new " + java + "{" + string.Join(", ", seps) + "}") + ", " + count + ", " + options + ")";
    }

    // StringBuilder.append writes true, 1.0E20 and null. C# writes True, 1E+20 and nothing.
    static string AppendText(ITypeSymbol type, string code)
    {
        switch (type.SpecialType)
        {
            case SpecialType.System_Char: case SpecialType.System_Int16: case SpecialType.System_Int32: case SpecialType.System_Int64: return code;
        }
        if (type.SpecialType == SpecialType.System_UInt64) return "Long.toUnsignedString(" + code + ")";
        return type is IArrayTypeSymbol ? code : "CsRuntime.str(" + code + ")";
    }

    // The trap never returns, but javac needs its type where it is an operand: trap("...") < 0.
    static string TrapType(ITypeSymbol t)
    {
        return t != null && t.IsValueType && t.SpecialType != SpecialType.System_Void && t.SpecialType != SpecialType.None || t?.SpecialType == SpecialType.System_String
            ? "<" + JavaType(t, boxed: true) + ">" : "";
    }

    static string JavaType(ITypeSymbol t, bool boxed = false)
    {
        if (t == null) return "Object";
        if (t is IArrayTypeSymbol arr)
        {
            if (arr.Rank > 1 && (arr.ElementType is IArrayTypeSymbol || arr.ElementType.SpecialType == SpecialType.System_Byte)) _errors.Add("unsupported array of " + arr.Rank + " dimensions: " + arr);
            if (arr.Rank > 1) return JavaType(arr.ElementType) + string.Concat(Enumerable.Repeat("[]", arr.Rank));
            if (arr.ElementType.SpecialType == SpecialType.System_Byte) return "byte[]";
            return JavaType(arr.ElementType) + "[]";
        }
        if (t is INamedTypeSymbol nt)
        {
            if (nt.OriginalDefinition.SpecialType == SpecialType.System_Nullable_T)
            {
                return JavaType(nt.TypeArguments[0], boxed: true);
            }
            if (IsLowered(nt)) return "CsRuntime.Cs" + nt.Name + "<" + JavaType(nt.TypeArguments[0], true) + ">";
            if (TaskType(nt) is string task) return task;
            if (nt.IsTupleType) return TupleType(nt) + "<" + string.Join(", ", nt.TupleElements.Select(x => JavaType(x.Type, true))) + ">";
            var full = nt.ConstructedFrom.ToDisplayString();
            switch (nt.SpecialType)
            {
                case SpecialType.System_Void: return "void";
                case SpecialType.System_Boolean: return boxed ? "Boolean" : "boolean";
                case SpecialType.System_Byte: return boxed ? "Integer" : "int";
                case SpecialType.System_SByte: return boxed ? "Byte" : "byte";
                case SpecialType.System_Int16: return boxed ? "Short" : "short";
                case SpecialType.System_UInt16: return boxed ? "Integer" : "int";
                case SpecialType.System_Char: return boxed ? "Character" : "char";
                case SpecialType.System_Int32: return boxed ? "Integer" : "int";
                case SpecialType.System_UInt32: return boxed ? "Long" : "long";
                case SpecialType.System_Int64: return boxed ? "Long" : "long";
                case SpecialType.System_UInt64: return boxed ? "Long" : "long";
                case SpecialType.System_Single: return boxed ? "Float" : "float";
                case SpecialType.System_Double: return boxed ? "Double" : "double";
                case SpecialType.System_Decimal: return "java.math.BigDecimal";
                case SpecialType.System_String: return "String";
                case SpecialType.System_Object: return "Object";
            }
            if (full == "System.Collections.Generic.List<T>" || full == "System.Collections.Generic.IList<T>" ||
                full == "System.Collections.Generic.IEnumerable<T>" || full == "System.Collections.Generic.ICollection<T>" ||
                full == "System.Collections.ObjectModel.ReadOnlyCollection<T>" || full == "System.Collections.Generic.IReadOnlyList<T>" || full == "System.Collections.Generic.IReadOnlyCollection<T>")
                return "List<" + JavaType(nt.TypeArguments[0], boxed: true) + ">";
            if (full == "System.Collections.Generic.Dictionary<TKey, TValue>" || full == "System.Collections.Generic.IDictionary<TKey, TValue>" || full == "System.Collections.Generic.IReadOnlyDictionary<TKey, TValue>")
                return "Map<" + JavaType(nt.TypeArguments[0], boxed: true) + ", " + JavaType(nt.TypeArguments[1], boxed: true) + ">";
            if (full == "System.Linq.IOrderedEnumerable<TElement>") return "CsRuntime.CsOrdered<" + JavaType(nt.TypeArguments[0], boxed: true) + ">";
            if (IsEnumerator(nt)) return "CsRuntime.CsEnumerator<" + JavaType((nt.TypeArguments.Length > 0 ? nt.TypeArguments : nt.ContainingType.TypeArguments)[0], boxed: true) + ">";
            if (full == "System.Collections.Generic.HashSet<T>" || full == "System.Collections.Generic.ISet<T>")
                return "Set<" + JavaType(nt.TypeArguments[0], boxed: true) + ">";
            if (full == "System.Collections.Generic.SortedDictionary<TKey, TValue>")
                return "Map<" + JavaType(nt.TypeArguments[0], boxed: true) + ", " + JavaType(nt.TypeArguments[1], boxed: true) + ">";
            if (full == "System.Collections.Generic.SortedSet<T>")
                return "Set<" + JavaType(nt.TypeArguments[0], boxed: true) + ">";
            if (full == "System.Text.RegularExpressions.Match") return "CsRuntime.CsMatch";
            if (full == "System.Text.RegularExpressions.Group") return "CsRuntime.CsGroup";
            if (full == "System.DateTime") return "CsRuntime.CsDateTime";
            if (full == "System.TimeSpan") return "CsRuntime.CsTimeSpan";
            if (full == "System.Diagnostics.Stopwatch") return "CsRuntime.CsStopwatch";
            if (full == "System.Guid") return "CsRuntime.CsGuid";
            if (full == "System.Numerics.BigInteger") return "java.math.BigInteger";
            if (full == "System.Linq.IGrouping<TKey, TElement>")
                return "CsRuntime.CsGrouping<" + JavaType(nt.TypeArguments[0], boxed: true) + ", " + JavaType(nt.TypeArguments[1], boxed: true) + ">";
            if (full == "System.Collections.Generic.Queue<T>")
                return "Deque<" + JavaType(nt.TypeArguments[0], boxed: true) + ">";
            if (full == "System.Collections.Generic.Stack<T>")
                return "Deque<" + JavaType(nt.TypeArguments[0], boxed: true) + ">";
            if (full == "System.Collections.Generic.KeyValuePair<TKey, TValue>")
                return "Map.Entry<" + JavaType(nt.TypeArguments[0], boxed: true) + ", " + JavaType(nt.TypeArguments[1], boxed: true) + ">";
            if (full == "System.Text.StringBuilder") return "StringBuilder";
            if (full == "System.Exception") return "CsRuntime.CsException";
            if (BclExceptions.Contains(full)) return "CsRuntime.Cs" + nt.Name;
            if (full == "System.InvalidOperationException") return "CsRuntime.CsInvalidOperationException";
            if (full == "System.ArgumentException") return "CsRuntime.CsArgumentException";
            if (full == "System.ArgumentNullException") return "CsRuntime.CsArgumentNullException";
            if (full == "System.ArgumentOutOfRangeException") return "CsRuntime.CsArgumentOutOfRangeException";
            if (full == "System.Collections.Generic.KeyNotFoundException") return "CsRuntime.CsKeyNotFoundException";
            if (full == "System.OverflowException") return "CsRuntime.CsOverflowException";
            if (full == "System.DivideByZeroException") return "CsRuntime.CsDivideByZeroException";
            if (full == "System.FormatException") return "CsRuntime.CsFormatException";
            if (full == "System.NotSupportedException") return "CsRuntime.CsNotSupportedException";
            if (full.StartsWith("System.Func<"))
            {
                var n = nt.TypeArguments.Length;
                if (n == 1) return "Supplier<" + JavaType(nt.TypeArguments[0], true) + ">";
                if (n == 2) return "Function<" + JavaType(nt.TypeArguments[0], true) + ", " + JavaType(nt.TypeArguments[1], true) + ">";
                if (n == 3) return "BiFunction<" + JavaType(nt.TypeArguments[0], true) + ", " + JavaType(nt.TypeArguments[1], true) + ", " + JavaType(nt.TypeArguments[2], true) + ">";
            }
            if (full.StartsWith("System.Action<"))
            {
                var n = nt.TypeArguments.Length;
                if (n == 1) return "Consumer<" + JavaType(nt.TypeArguments[0], true) + ">";
                if (n == 2) return "BiConsumer<" + JavaType(nt.TypeArguments[0], true) + ", " + JavaType(nt.TypeArguments[1], true) + ">";
            }
            if (full == "System.Action") return "Runnable";
            if (full.StartsWith("System.Func<") || full.StartsWith("System.Action<"))
            {
                var most = full.StartsWith("System.Func<") ? 5 : 4;
                if (nt.TypeArguments.Length > most) { _errors.Add("unsupported delegate " + full); return "Object"; }
                return "CsRuntime.Cs" + nt.Name + nt.TypeArguments.Length + "<" + string.Join(", ", nt.TypeArguments.Select(a => JavaType(a, true))) + ">";
            }
            if (full.StartsWith("System.Comparison<")) return "Comparator<" + JavaType(nt.TypeArguments[0], true) + ">";
            if (full.StartsWith("System.Linq.ILookup<") || full == "System.Linq.ILookup<TKey, TElement>") return "CsRuntime.CsLookup<" + string.Join(", ", nt.TypeArguments.Select(a => JavaType(a, true))) + ">";
            if (full.StartsWith("System.Predicate<")) return "Predicate<" + JavaType(nt.TypeArguments[0], true) + ">";
            var all = new List<ITypeSymbol>();   // a class inside a generic one is static in Java, so it has the outer parameters itself
            if (nt.TypeKind != TypeKind.Enum) for (var t0 = nt; t0 != null; t0 = t0.ContainingType) all.InsertRange(0, t0.TypeArguments);
            if (all.Count > 0) return SafeId(nt.Name) + "<" + string.Join(", ", all.Select(a => JavaType(a, true))) + ">";
            return SafeId(nt.Name);
        }
        return SafeId(t.Name);
    }

    static string DefaultVal(ITypeSymbol t)
    {
        if (t == null) return "null";
        switch (t.SpecialType)
        {
            case SpecialType.System_Boolean: return "false";
            case SpecialType.System_Byte:
            case SpecialType.System_SByte:
            case SpecialType.System_Int16:
            case SpecialType.System_UInt16:
            case SpecialType.System_Int32:
            case SpecialType.System_UInt32:
            case SpecialType.System_Char: return "0";
            case SpecialType.System_Int64:
            case SpecialType.System_UInt64: return "0L";
            case SpecialType.System_Single: return "0.0f";
            case SpecialType.System_Double: return "0.0";
            case SpecialType.System_Decimal: return "java.math.BigDecimal.ZERO";
            default:
                if (t.ToDisplayString() == "System.Threading.CancellationToken") return "CsRuntime.CsCancellationToken.NONE";
                if (t.TypeKind == TypeKind.Struct && t is INamedTypeSymbol ns && _structs.Contains(ns))
                    return "new " + JavaType(ns) + "()";
                if (t.TypeKind == TypeKind.Enum && _userTypes.Contains(t))
                {
                    if (!t.GetMembers().OfType<IFieldSymbol>().Any(f => f.HasConstantValue && Convert.ToDecimal(f.ConstantValue) == 0)) _errors.Add("unsupported default of enum " + t + ", which has no member with the value 0");
                    return "CsRuntime.zero(" + JavaType(t) + ".class)";
                }
                if (t is INamedTypeSymbol tuple && tuple.IsTupleType) return "new " + TupleType(tuple) + "<>(" + string.Join(", ", tuple.TupleElements.Select(x => BoxedDefault(x.Type))) + ")";
                return "null";
        }
    }

    /// <summary>A named delegate is an interface with the one method ``invoke``.</summary>
    static string EmitDelegate(DelegateDeclarationSyntax dd, string ind)
    {
        var sym = _model.GetDeclaredSymbol(dd);
        var invoke = sym.DelegateInvokeMethod;
        if (invoke.Parameters.Any(p => p.RefKind != RefKind.None || p.IsParams || p.HasExplicitDefaultValue) || AllTypeParameters(sym.ContainingType).Count > 0)
            _errors.Add(dd.GetLocation() + ": unsupported delegate " + dd.Identifier.Text);
        return ind + "@FunctionalInterface\n" + ind + "public interface " + SafeId(sym.Name) + (sym.TypeParameters.Length == 0 ? "" : "<" + string.Join(", ", sym.TypeParameters.Select(TypeParameter)) + ">") + " {\n"
            + ind + "    " + (invoke.ReturnsVoid ? "void" : JavaType(invoke.ReturnType)) + " invoke(" + string.Join(", ", invoke.Parameters.Select(p => JavaType(p.Type) + " " + SafeId(p.Name))) + ");\n" + ind + "}\n";
    }
    static bool IsNamedDelegate(ITypeSymbol t) => t is INamedTypeSymbol n && n.TypeKind == TypeKind.Delegate && n.Locations.Any(l => l.IsInSource);

    static string EmitType(BaseTypeDeclarationSyntax td, string ind, ref int methodCount, IMethodSymbol entry)
    {
        var sb = new StringBuilder();
        var sym = _model.GetDeclaredSymbol(td) as INamedTypeSymbol;
        var name = SafeId(td.Identifier.Text);

        if (td is EnumDeclarationSyntax ed)
        {
            // The order .NET lists them in, which is that of their numbers.
            var members = ed.Members.Select(m => (IFieldSymbol)_model.GetDeclaredSymbol(m)).Select(m => Tuple.Create(SafeId(m.Name), Convert.ToDecimal(m.ConstantValue))).OrderBy(m => m.Item2 < 0).ThenBy(m => m.Item2).ToList();
            if (members.Select(m => m.Item2).Distinct().Count() < members.Count || members.Any(m => m.Item2 > long.MaxValue)) _errors.Add(ed.GetLocation() + ": unsupported enum " + name + " with two names for a number or one beyond a long");
            sb.Append(ind).Append("public enum ").Append(name).Append(" implements CsRuntime.CsValued {\n");
            sb.Append(ind).Append("    ").Append(string.Join(", ", members.Select(m => m.Item1 + "(" + m.Item2 + (m.Item2 > int.MaxValue || m.Item2 < int.MinValue ? "L" : "") + ")"))).Append(";\n");
            sb.Append(ind).Append("    private final long value_;\n");
            sb.Append(ind).Append("    ").Append(name).Append("(long value) { value_ = value; }\n");
            sb.Append(ind).Append("    public long enumValue() { return value_; }\n");
            sb.Append(ind).Append("    public static ").Append(name).Append(" of(long value) { return CsRuntime.enumOf(").Append(name).Append(".class, value); }\n");
            sb.Append(ind).Append("}\n");
            return sb.ToString();
        }

        var isRecord = sym != null && sym.IsRecord;
        var isStruct = sym != null && sym.TypeKind == TypeKind.Struct;
        var isInterface = td is InterfaceDeclarationSyntax;
        var tdSyntax = (TypeDeclarationSyntax)td;
        var kw = isInterface ? "interface" : "class";
        var mods = ind + "public " + (ind.Length > 0 ? "static " : "") + (sym != null && sym.IsAbstract && !isInterface ? "abstract " : "") + kw + " " + name;

        if (AllTypeParameters(sym).Count > 0) mods += "<" + string.Join(", ", AllTypeParameters(sym).Select(TypeParameter)) + ">";
        var ext = sym?.BaseType;
        if (!isInterface && !isStruct && ext != null && ext.SpecialType != SpecialType.System_Object && ext.SpecialType != SpecialType.System_ValueType)
        {
            mods += " extends " + JavaType(ext);
        }
        if (sym != null && sym.Interfaces.Length > 0)
        {
            var itfs = sym.Interfaces.Where(i => _userTypes.Contains(i.OriginalDefinition)).Select(i => JavaType(i)).ToList();
            itfs.AddRange(sym.Interfaces.Where(i => IsOrder(i, sym)).Select(i => "Comparable<" + JavaType(i.TypeArguments[0], true) + ">"));
            itfs.AddRange(sym.Interfaces.Where(IsSequence).Select(i => "CsRuntime.CsEnumerable<" + JavaType(i.TypeArguments[0], true) + ">"));
            itfs.AddRange(sym.Interfaces.Where(IsEnumerator).Select(i => "CsRuntime.CsEnumerator<" + JavaType(i.TypeArguments[0], true) + ">"));
            if (sym.Interfaces.Any(IsEnumerator) && sym.GetMembers().OfType<IMethodSymbol>().Any(m => m.Name.EndsWith("Dispose") && m.DeclaringSyntaxReferences.Any(r => r.GetSyntax() is MethodDeclarationSyntax d && (d.ExpressionBody != null || d.Body?.Statements.Count > 0))))
                Refuse(tdSyntax, "enumerator that does something in Dispose " + name);
            if (itfs.Count > 0) mods += (isInterface ? " extends " : " implements ") + string.Join(", ", itfs);
        }
        if (isRecord && !isStruct && !(sym.BaseType != null && _userTypes.Contains(sym.BaseType))) mods += mods.Contains(" implements ") ? ", Cloneable" : " implements Cloneable";
        sb.Append(mods).Append(" {\n");

        // Struct default constructor and .copy() helper for value semantics.
        var structFields = new List<Tuple<string, ITypeSymbol>>();

        if (isRecord) sb.Append(EmitRecord(tdSyntax, sym, name, ind, structFields));
        if (sym != null && !isInterface && sym.Interfaces.FirstOrDefault(IsSequence) is INamedTypeSymbol listed)
            sb.Append(ind).Append("    @Override public Iterator<").Append(JavaType(listed.TypeArguments[0], true)).Append("> iterator() { return CsRuntime.iterator(GetEnumerator()); }\n");
        var staticBlocks = "";
        foreach (var mem in tdSyntax.Members)
        {
            if (IsUntypedTwin(mem)) continue;
            var held = _hoist;
            _hoist = new List<string>();
            if (mem is FieldDeclarationSyntax fd)
            {
                var isStatic = fd.Modifiers.Any(m => m.IsKind(SyntaxKind.StaticKeyword) || m.IsKind(SyntaxKind.ConstKeyword));
                foreach (var v in fd.Declaration.Variables)
                {
                    var vs = _model.GetDeclaredSymbol(v) as IFieldSymbol;
                    var fty = JavaType(vs?.Type);
                    var fn = SafeId(v.Identifier.Text);
                    if (!isStatic && isStruct && vs != null) structFields.Add(Tuple.Create(fn, vs.Type));
                    var init = v.Initializer != null ? " = " + EmitExprForType(v.Initializer.Value, vs?.Type) : " = " + DefaultVal(vs?.Type);
                    sb.Append(ind).Append("    public ").Append(isStatic ? "static " : "").Append(fty).Append(" ").Append(fn).Append(init).Append(";\n");
                }
            }
            else if (mem is EventFieldDeclarationSyntax events && !isInterface && events.Declaration.Variables.All(v => (_model.GetDeclaredSymbol(v) as IEventSymbol)?.Type.ToDisplayString().StartsWith("System.Action") == true && !_model.GetDeclaredSymbol(v).IsVirtual))
            {
                foreach (var v in events.Declaration.Variables)
                {
                    var es = (IEventSymbol)_model.GetDeclaredSymbol(v);
                    sb.Append(ind).Append("    public ").Append(es.IsStatic ? "static " : "").Append(JavaType(es.Type)).Append(" ").Append(SafeId(es.Name)).Append(" = null;\n");
                }
            }
            else if (mem is PropertyDeclarationSyntax pd)
            {
                var ps = _model.GetDeclaredSymbol(pd) as IPropertySymbol;
                var pty = JavaType(ps?.Type);
                var pn = SafeId(pd.Identifier.Text);
                var isStatic = pd.Modifiers.Any(m => m.IsKind(SyntaxKind.StaticKeyword));
                var sfx = isStatic ? "static " : "";
                if (pd.ExpressionBody != null)
                {
                    sb.Append(ind).Append("    public ").Append(sfx).Append(pty).Append(" get_").Append(pn).Append("() { ").Append(EmitReturn(pd.ExpressionBody.Expression, false)).Append(" }\n");
                }
                else if (pd.AccessorList != null)
                {
                    var getA = pd.AccessorList.Accessors.FirstOrDefault(a => a.IsKind(SyntaxKind.GetAccessorDeclaration));
                    var setA = pd.AccessorList.Accessors.FirstOrDefault(a => a.IsKind(SyntaxKind.SetAccessorDeclaration) || a.IsKind(SyntaxKind.InitAccessorDeclaration));
                    var auto = getA != null && getA.Body == null && getA.ExpressionBody == null && !isInterface && !ps.IsAbstract;
                    if (getA != null && getA.Body == null && getA.ExpressionBody == null && !auto)
                    {
                        var kind = isInterface ? "" : "public abstract ";
                        sb.Append(ind).Append("    ").Append(kind).Append(pty).Append(" get_").Append(pn).Append("();\n");
                        if (setA != null) sb.Append(ind).Append("    ").Append(kind).Append("void set_").Append(pn).Append("(").Append(pty).Append(" value);\n");
                        _hoist = held;
                        continue;
                    }
                    if (auto)
                    {
                        var init = pd.Initializer != null ? " = " + EmitExprForType(pd.Initializer.Value, ps?.Type) : " = " + DefaultVal(ps?.Type);
                        sb.Append(ind).Append("    private ").Append(sfx).Append(pty).Append(" _prop_").Append(pn).Append(init).Append(";\n");
                        if (!isStatic && isStruct && ps != null) structFields.Add(Tuple.Create("_prop_" + pn, ps.Type));
                        sb.Append(ind).Append("    public ").Append(sfx).Append(pty).Append(" get_").Append(pn).Append("() { return ").Append(isStatic ? name + "." : "this.").Append("_prop_").Append(pn).Append("; }\n");
                        if (setA != null)
                            sb.Append(ind).Append("    public ").Append(sfx).Append("void set_").Append(pn).Append("(").Append(pty).Append(" value) { ").Append(isStatic ? name + "." : "this.").Append("_prop_").Append(pn).Append(" = value; }\n");
                    }
                    else
                    {
                        if (getA != null)
                        {
                            sb.Append(ind).Append("    public ").Append(sfx).Append(pty).Append(" get_").Append(pn).Append("()");
                            sb.Append(getA.Body != null ? " {\n" + EmitBlockBody(getA.Body.Statements, ind + "        ") + ind + "    }\n" : " { " + EmitReturn(getA.ExpressionBody.Expression, false) + " }\n");
                        }
                        if (setA != null)
                        {
                            sb.Append(ind).Append("    public ").Append(sfx).Append("void set_").Append(pn).Append("(").Append(pty).Append(" value)");
                            sb.Append(setA.Body != null ? " {\n" + EmitBlockBody(setA.Body.Statements, ind + "        ") + ind + "    }\n" : " { " + EmitReturn(setA.ExpressionBody.Expression, true) + " }\n");
                        }
                    }
                }
            }
            else if (mem is ConstructorDeclarationSyntax cd)
            {
                methodCount++;
                var body = cd.Body != null ? EmitBody(cd.Body, cd.ParameterList.Parameters, ind + "        ")
                    : cd.ExpressionBody != null ? ind + "        " + EmitReturn(cd.ExpressionBody.Expression, true) + "\n" : "";
                if (cd.Modifiers.Any(m => m.IsKind(SyntaxKind.StaticKeyword))) staticBlocks = ind + "    static {\n" + body + ind + "    }\n";   // after every static field
                else
                {
                    var parms = EmitParams(cd.ParameterList.Parameters);
                    sb.Append(ind).Append("    public ").Append(name).Append("(").Append(string.Join(", ", parms)).Append(") {\n");
                    if (cd.Initializer != null)
                    {
                        var call = cd.Initializer.IsKind(SyntaxKind.BaseConstructorInitializer) ? "super" : "this";
                        sb.Append(ind).Append("        ").Append(call).Append("(").Append(string.Join(", ", Arguments(cd.Initializer.ArgumentList, _model.GetSymbolInfo(cd.Initializer).Symbol as IMethodSymbol, cd.Initializer))).Append(");\n");
                        if (_hoist.Count > 0) _errors.Add(cd.Initializer.GetLocation() + ": unsupported expression in a constructor initializer " + cd.Initializer);
                    }
                    sb.Append(body).Append(ind).Append("    }\n");
                }
            }
            else if (mem is MethodDeclarationSyntax md)
            {
                methodCount++;
                var ms = _model.GetDeclaredSymbol(md);
                var isEntryMethod = entry != null && SymbolEqualityComparer.Default.Equals(entry, ms) && ms.ReturnsVoid;
                if (!isEntryMethod && entry != null && SymbolEqualityComparer.Default.Equals(entry, ms))
                    sb.Append(ind).Append("    public static void main(String[] args) {\n").Append(ind).Append("        int code = ").Append(MethodName(ms)).Append(ms.Parameters.Length == 0 ? "();\n" : "(args);\n")
                        .Append(ind).Append("        System.out.flush();\n").Append(ind).Append("        if (code != 0) System.exit(code);\n").Append(ind).Append("    }\n");
                var isStatic = md.Modifiers.Any(m => m.IsKind(SyntaxKind.StaticKeyword));
                var isAbstract = md.Modifiers.Any(m => m.IsKind(SyntaxKind.AbstractKeyword));
                var ret = isEntryMethod ? "void" : JavaType(ms?.ReturnType);
                var mname = isEntryMethod ? "main" : MethodName(ms);
                if (md.Modifiers.Any(m => m.IsKind(SyntaxKind.AsyncKeyword))) _errors.Add(md.GetLocation() + ": unsupported async method " + mname);
                if (md.ExplicitInterfaceSpecifier != null && !PlainlyPublic(ms)) _errors.Add(md.GetLocation() + ": unsupported explicit interface method " + mname);
                var tps = md.TypeParameterList != null ? "<" + string.Join(", ", ms.TypeParameters.Select(TypeParameter)) + "> " : "";
                var parms = isEntryMethod ? new List<string> { "String[] args" } : EmitParams(md.ParameterList.Parameters);
                var hdr = ind + "    public " + (isStatic ? "static " : "") + (isAbstract ? "abstract " : "") + tps + ret + " " + mname + "(" + string.Join(", ", parms) + ")";
                if (isInterface && md.Body == null && md.ExpressionBody == null)
                {
                    sb.Append(hdr).Append(";\n");
                }
                else if (isAbstract)
                {
                    sb.Append(hdr).Append(";\n");
                }
                else if (md.ExpressionBody != null)
                {
                    sb.Append(hdr).Append(" { ").Append(EmitReturn(md.ExpressionBody.Expression, ms != null && ms.ReturnsVoid)).Append(" }\n");
                }
                else
                {
                    sb.Append(isInterface && !isStatic ? hdr.Replace("    public ", "    default ") : hdr).Append(" {\n");
                    if (md.Body != null) sb.Append(EmitBody(md.Body, isEntryMethod && ms.Parameters.Length == 0 ? default : md.ParameterList.Parameters, ind + "        "));
                    sb.Append(ind).Append("    }\n");
                }
            }
            else if (mem is DelegateDeclarationSyntax named) sb.Append(EmitDelegate(named, ind + "    "));
            else if (mem is BaseTypeDeclarationSyntax nested)
            {
                sb.Append(EmitType(nested, ind + "    ", ref methodCount, entry));
            }
            else if (mem is OperatorDeclarationSyntax || mem is ConversionOperatorDeclarationSyntax)
            {
                methodCount++;
                var od = (BaseMethodDeclarationSyntax)mem;
                var os = (IMethodSymbol)_model.GetDeclaredSymbol(od);
                sb.Append(ind).Append("    public static ").Append(JavaType(os.ReturnType)).Append(" ").Append(OperatorName(os)).Append("(").Append(string.Join(", ", EmitParams(od.ParameterList.Parameters))).Append(")");
                sb.Append(od.Body != null ? " {\n" + EmitBody(od.Body, od.ParameterList.Parameters, ind + "        ") + ind + "    }\n" : " { " + EmitReturn(od.ExpressionBody.Expression, false) + " }\n");
            }
            else if (mem is IndexerDeclarationSyntax xd)
            {
                methodCount++;
                var xs = (IPropertySymbol)_model.GetDeclaredSymbol(xd);
                var parms = string.Join(", ", EmitParams(xd.ParameterList.Parameters));
                var xty = JavaType(xs.Type);
                if (xd.ExpressionBody != null) sb.Append(ind).Append("    public ").Append(xty).Append(" get" + Item(xs) + "(").Append(parms).Append(") { ").Append(EmitReturn(xd.ExpressionBody.Expression, false)).Append(" }\n");
                else foreach (var accessor in xd.AccessorList.Accessors)
                {
                    var reads = accessor.IsKind(SyntaxKind.GetAccessorDeclaration);
                    sb.Append(ind).Append("    public ").Append(reads ? xty + " get" + Item(xs) + "(" + parms : "void set" + Item(xs) + "(" + parms + ", " + xty + " value").Append(")");
                    if (accessor.Body != null) sb.Append(" {\n").Append(EmitBlockBody(accessor.Body.Statements, ind + "        ")).Append(ind).Append("    }\n");
                    else if (accessor.ExpressionBody != null) sb.Append(" { ").Append(EmitReturn(accessor.ExpressionBody.Expression, !reads)).Append(" }\n");
                    else _errors.Add(accessor.GetLocation() + ": unsupported indexer without a body");
                }
            }
            else _errors.Add(mem.GetLocation() + ": unsupported member " + mem.Kind());
            if (_hoist.Count > 0) _errors.Add(mem.GetLocation() + ": unsupported expression outside of a method");
            _hoist = held;
            foreach (var lifted in _lifted) sb.Append(lifted);
            _lifted.Clear();
        }

        sb.Append(staticBlocks);
        if (sym != null && !isInterface) sb.Append(EmitIdentity(sym, name, ind, isStruct, structFields));
        if (isStruct)
        {
            var hasDefaultCtor = tdSyntax.Members.OfType<ConstructorDeclarationSyntax>().Any(c => c.ParameterList.Parameters.Count == 0);
            if (!hasDefaultCtor) sb.Append(ind).Append("    public ").Append(name).Append("() {}\n");
            sb.Append(ind).Append("    public ").Append(name).Append(TypeParameters(sym)).Append(" copy() {\n");
            sb.Append(ind).Append("        ").Append(name).Append(TypeParameters(sym)).Append(" _c = new ").Append(name).Append(TypeParameters(sym)).Append("();\n");
            foreach (var sf in structFields)
            {
                var expr = IsCopied(sf.Item2) ? "this." + sf.Item1 + ".copy()" : "this." + sf.Item1;
                sb.Append(ind).Append("        _c.").Append(sf.Item1).Append(" = ").Append(expr).Append(";\n");
            }
            sb.Append(ind).Append("        return _c;\n");
            sb.Append(ind).Append("    }\n");
        }

        sb.Append(ind).Append("}\n");
        return sb.ToString();
    }

    static List<string> EmitParams(SeparatedSyntaxList<ParameterSyntax> parms)
    {
        var outList = new List<string>();
        foreach (var p in parms)
        {
            var ps = _model.GetDeclaredSymbol(p);
            var isRefOut = p.Modifiers.Any(m => m.IsKind(SyntaxKind.RefKeyword) || m.IsKind(SyntaxKind.OutKeyword));
            var isParams = p.Modifiers.Any(m => m.IsKind(SyntaxKind.ParamsKeyword));
            var ty = isRefOut ? "CsRuntime.CsRef<" + JavaType(ps?.Type, true) + ">"
                   : isParams && ps?.Type is IArrayTypeSymbol pa ? JavaType(pa.ElementType) + "..."
                   : JavaType(ps?.Type);
            outList.Add(ty + " " + SafeId(p.Identifier.Text) + (ps != null && _boxedParams.Contains(ps) ? "_in" : ""));
        }
        return outList;
    }

    static string EmitBlockBody(IReadOnlyList<StatementSyntax> stmts, string ind)
    {
        var sb = new StringBuilder();
        for (var i = 0; i < stmts.Count; i++)
        {
            sb.Append(EmitStmt(stmts[i], ind));
            if ((stmts[i] is ThrowStatementSyntax || stmts[i] is ReturnStatementSyntax || stmts[i] is BreakStatementSyntax || stmts[i] is ContinueStatementSyntax) && !stmts.Skip(i + 1).Any(s => s is LabeledStatementSyntax || s is LocalFunctionStatementSyntax || s is LocalDeclarationStatementSyntax)) break;   // Java refuses code that is never reached
            if (!(stmts[i] is LocalDeclarationStatementSyntax ld) || ld.UsingKeyword.IsKind(SyntaxKind.None)) continue;
            var rest = EmitBlockBody(stmts.Skip(i + 1).ToList(), ind + "    ");   // ``using var x``: to the end of the block
            foreach (var v in ld.Declaration.Variables.Reverse()) rest = Disposed(SafeId(v.Identifier.Text), rest, ind);
            return sb.Append(rest).ToString();
        }
        return sb.ToString();
    }

    static string Disposed(string name, string body, string ind)
        => ind + "try {\n" + body + ind + "} finally {\n" + ind + "    if (" + name + " != null) " + name + ".Dispose();\n" + ind + "}\n";

    // Expressions may need a variable of their own; it is declared before the statement.
    static string EmitStmt(StatementSyntax st, string ind)
    {
        var outer = _hoist;
        _hoist = new List<string>();
        var code = EmitPlain(st, ind);
        var own = _hoist;
        _hoist = outer;
        if (own.Count == 0) return code;
        if (st is LocalDeclarationStatementSyntax || st is ExpressionStatementSyntax || st is IfStatementSyntax || st is ReturnStatementSyntax || st is ThrowStatementSyntax)
            return string.Concat(own.Select(x => ind + x + "\n")) + code;
        return ind + "{\n" + string.Concat(own.Select(x => ind + x + "\n")) + code + ind + "}\n";
    }

    static string EmitPlain(StatementSyntax st, string ind)
    {
        if (st is EmptyStatementSyntax) return ind + ";\n";
        if (st is CheckedStatementSyntax plain && plain.IsKind(SyntaxKind.UncheckedStatement)) return EmitStmt(plain.Block, ind);   // Java never checks
        if (st is BlockSyntax b) return ind + "{\n" + EmitBlockBody(b.Statements, ind + "    ") + ind + "}\n";
        if (st is LocalDeclarationStatementSyntax ld)
        {
            var sb = new StringBuilder();
            var tInfo = _model.GetTypeInfo(ld.Declaration.Type);
            var ty = JavaType(tInfo.Type);
            foreach (var v in ld.Declaration.Variables)
            {
                var nm = SafeId(v.Identifier.Text);
                var lsym = _model.GetDeclaredSymbol(v) as ILocalSymbol;
                var init = v.Initializer != null ? EmitExprForType(v.Initializer.Value, tInfo.Type) : BoxedDefault(tInfo.Type);
                if (lsym != null && _refOutLocals.Contains(lsym))
                {
                    var boxedTy = JavaType(tInfo.Type, boxed: true);
                    sb.Append(ind).Append("CsRuntime.CsRef<").Append(boxedTy).Append("> ").Append(nm).Append(" = new CsRuntime.CsRef<>(").Append(init).Append(");\n");
                }
                else
                {
                    sb.Append(ind).Append(ty).Append(" ").Append(nm).Append(" = ").Append(init).Append(";\n");
                }
            }
            return sb.ToString();
        }
        if (st is ExpressionStatementSyntax es)
        {
            if (es.Expression is InvocationExpressionSyntax byRef && EmitByReference(byRef, ind) is string swapped) return swapped;
            if (es.Expression is AssignmentExpressionSyntax parts && (parts.Left is TupleExpressionSyntax || parts.Left is DeclarationExpressionSyntax)) return EmitDeconstruction(parts, ind);
            var code = EmitExpr(es.Expression);
            if (code.StartsWith("(") && !IsMemberOfGroup(code) && es.Expression is AssignmentExpressionSyntax || es.Expression is ConditionalAccessExpressionSyntax && !code.EndsWith(")")) code = "CsRuntime.yes(" + code + ")";
            return ind + code + ";\n";
        }
        if (st is LabeledStatementSyntax marked) return EmitStmt(marked.Statement, ind);   // goto itself is refused
        if (st is LocalFunctionStatementSyntax local) return EmitLocalFunction(local);
        if (st is ForEachVariableStatementSyntax fv) return EmitForEachParts(fv, ind);
        if (st is CheckedStatementSyntax inner) return EmitStmt(inner.Block, ind);
        if (st is LockStatementSyntax guard) return ind + "synchronized (" + EmitExpr(guard.Expression) + ") {\n" + EmitStmtBody(guard.Statement, ind + "    ") + ind + "}\n";
        if (st is ReturnStatementSyntax rs) return rs.Expression == null ? ind + "return;\n" : ind + "return " + EmitExprForType(rs.Expression, _model.GetTypeInfo(rs.Expression).ConvertedType) + ";\n";
        if (st is IfStatementSyntax ifs)
        {
            var sb = new StringBuilder();
            sb.Append(ind).Append("if (").Append(EmitExpr(ifs.Condition)).Append(") ");
            sb.Append(ifs.Statement is BlockSyntax ib ? "{\n" + EmitBlockBody(ib.Statements, ind + "    ") + ind + "}\n" : "{\n" + EmitStmt(ifs.Statement, ind + "    ") + ind + "}\n");
            if (ifs.Else != null)
            {
                var next = ifs.Else.Statement is IfStatementSyntax ? EmitStmt(ifs.Else.Statement, ind) : null;
                if (next != null && next.TrimStart().StartsWith("if (")) sb.Append(ind).Append("else ").Append(next.TrimStart());
                else if (next != null) sb.Append(ind).Append("else {\n").Append(next).Append(ind).Append("}\n");
                else sb.Append(ind).Append("else {\n").Append(ifs.Else.Statement is BlockSyntax eb ? EmitBlockBody(eb.Statements, ind + "    ") : EmitStmt(ifs.Else.Statement, ind + "    ")).Append(ind).Append("}\n");
            }
            return sb.ToString();
        }
        if (st is WhileStatementSyntax ws)
            return ind + "while (" + EmitExpr(ws.Condition) + ") {\n" + EmitLoopBody(ws.Statement, ind + "    ") + ind + "}\n";
        if (st is DoStatementSyntax ds)
            return ind + "do {\n" + EmitLoopBody(ds.Statement, ind + "    ") + ind + "} while (" + EmitExpr(ds.Condition) + ");\n";
        if (st is ForStatementSyntax fs)
        {
            var init = fs.Declaration != null
                ? EmitForDecl(fs.Declaration)
                : string.Join(", ", fs.Initializers.Select(EmitExpr));
            var cond = fs.Condition != null ? EmitExpr(fs.Condition) : "";
            var inc = string.Join(", ", fs.Incrementors.Select(EmitExpr));
            return ind + "for (" + init + "; " + cond + "; " + inc + ") {\n" + EmitLoopBody(fs.Statement, ind + "    ") + ind + "}\n";
        }
        if (st is ForEachStatementSyntax fe)
        {
            var sym = _model.GetDeclaredSymbol(fe);
            var exprType = _model.GetTypeInfo(fe.Expression).Type;
            var iter = EmitExpr(fe.Expression);
            if (exprType is IArrayTypeSymbol grid && grid.Rank > 1) _errors.Add(fe.GetLocation() + ": unsupported foreach over an array of " + grid.Rank + " dimensions");
            if (sym != null && _refOutLocals.Contains(sym)) _errors.Add(fe.GetLocation() + ": unsupported loop variable passed by reference");
            if (exprType is INamedTypeSymbol pairs && pairs.ContainingType == null && pairs.ContainingNamespace?.ToDisplayString() == "System.Collections.Generic" && (pairs.Name == "Dictionary" || pairs.Name == "SortedDictionary"))
                iter = iter + ".entrySet()";
            if (exprType is IArrayTypeSymbol maybe && IsMaybeValue(maybe.ElementType)) iter = "CsRuntime.whole(" + iter + ")";
            if (exprType != null && exprType.SpecialType == SpecialType.System_String)
                iter = iter + ".toCharArray()";
            if (exprType is IArrayTypeSymbol bytes && bytes.ElementType.SpecialType == SpecialType.System_Byte)
            {
                var raw = "_b" + (++_tmp);   // a Java byte is signed
                return ind + "for (byte " + raw + " : " + iter + ") {\n" + ind + "    " + JavaType(sym?.Type) + " " + SafeId(fe.Identifier.Text) + " = " + raw + " & 0xFF;\n" + EmitLoopBody(fe.Statement, ind + "    ") + ind + "}\n";
            }
            return ind + "for (" + JavaType(sym?.Type) + " " + SafeId(fe.Identifier.Text) + " : " + iter + ") {\n" + EmitLoopBody(fe.Statement, ind + "    ") + ind + "}\n";
        }
        if (st is SwitchStatementSyntax sw)
        {
            if (!PlainSwitch(sw)) return EmitPatternSwitch(sw, ind);
            var sb = new StringBuilder();
            var label = _switchLabel;
            _switchLabel = null;
            sb.Append(ind).Append("switch (").Append(EmitExpr(sw.Expression)).Append(") {\n");
            foreach (var sec in sw.Sections)
            {
                foreach (var lbl in sec.Labels)
                {
                    if (lbl is CaseSwitchLabelSyntax cl) sb.Append(ind).Append("    case ").Append(CaseLabel(cl.Value)).Append(":\n");
                    else if (lbl is DefaultSwitchLabelSyntax) sb.Append(ind).Append("    default:\n");
                    else _errors.Add(lbl.GetLocation() + ": unsupported case label " + lbl);
                }
                sb.Append(EmitBlockBody(sec.Statements, ind + "        "));
            }
            _switchLabel = label;
            sb.Append(ind).Append("}\n");
            return sb.ToString();
        }
        if (st is BreakStatementSyntax) return ind + (_switchLabel == null ? "break;\n" : "break " + _switchLabel + ";\n");
        if (st is ContinueStatementSyntax) return ind + "continue;\n";
        if (st is ThrowStatementSyntax ts) return ind + "throw " + (ts.Expression == null ? _caught : EmitExpr(ts.Expression)) + ";\n";
        if (st is TryStatementSyntax tr)
        {
            var sb = new StringBuilder();
            sb.Append(ind).Append("try {\n").Append(EmitBlockBody(tr.Block.Statements, ind + "    ")).Append(ind).Append("}\n");
            sb.Append(EmitCatches(tr.Catches, ind));
            if (tr.Finally != null) sb.Append(ind).Append("finally {\n").Append(EmitBlockBody(tr.Finally.Block.Statements, ind + "    ")).Append(ind).Append("}\n");
            return sb.ToString();
        }
        if (st is UsingStatementSyntax us)
        {
            var sb = new StringBuilder();
            sb.Append(ind).Append("{\n");
            var names = new List<string>();
            if (us.Declaration != null)
            {
                var usedType = _model.GetTypeInfo(us.Declaration.Type).Type;
                foreach (var v in us.Declaration.Variables)
                {
                    names.Add(SafeId(v.Identifier.Text));
                    sb.Append(ind).Append(string.Concat(Enumerable.Repeat("    ", names.Count))).Append(JavaType(usedType)).Append(" ").Append(names.Last()).Append(" = ").Append(EmitExpr(v.Initializer.Value)).Append(";\n");
                    if (v != us.Declaration.Variables.Last()) sb.Append(ind).Append(string.Concat(Enumerable.Repeat("    ", names.Count))).Append("try {\n");
                }
            }
            else
            {
                names.Add("_u" + (++_tmp));
                sb.Append(ind).Append("    ").Append(JavaType(_model.GetTypeInfo(us.Expression).Type)).Append(" ").Append(names[0]).Append(" = ").Append(EmitExpr(us.Expression)).Append(";\n");
            }
            sb.Append(Disposed(names.Last(), EmitStmtBody(us.Statement, ind + "        "), ind + "    "));
            foreach (var outerName in names.AsEnumerable().Reverse().Skip(1))
                sb.Append(ind).Append("    } finally {\n").Append(ind).Append("        if (").Append(outerName).Append(" != null) ").Append(outerName).Append(".Dispose();\n").Append(ind).Append("    }\n");
            sb.Append(ind).Append("}\n");
            return sb.ToString();
        }
        _errors.Add(st.GetLocation().ToString() + ": unsupported statement " + st.Kind());
        return ind + "\n";
    }

    static string EmitForDecl(VariableDeclarationSyntax decl)
    {
        var type = _model.GetTypeInfo(decl.Type).Type;
        var boxed = decl.Variables.Count(v => _refOutLocals.Contains(_model.GetDeclaredSymbol(v) as ILocalSymbol));
        if (boxed > 0 && boxed < decl.Variables.Count) _errors.Add(decl.GetLocation() + ": unsupported loop variables, some of which a lambda captures");
        return (boxed > 0 ? "CsRuntime.CsRef<" + JavaType(type, true) + ">" : JavaType(type)) + " " + string.Join(", ", decl.Variables.Select(v =>
        {
            var init = v.Initializer != null ? EmitExprForType(v.Initializer.Value, type) : DefaultVal(type);
            return SafeId(v.Identifier.Text) + " = " + (boxed > 0 ? "new CsRuntime.CsRef<>(" + init + ")" : init);
        }));
    }

    static string EmitStmtBody(StatementSyntax st, string ind)
        => st is BlockSyntax b ? EmitBlockBody(b.Statements, ind) : EmitStmt(st, ind);

    // A branch of ?: in the type of the whole. An int next to a boxed Long would not compile, and two numbers would mix.
    static string EmitArm(ExpressionSyntax arm)
    {
        var info = _model.GetTypeInfo(arm);
        var code = EmitExpr(arm);
        var to = Kind(info.ConvertedType);
        var into = info.ConvertedType;
        if (IsLifted(into) && !IsLifted(info.Type) && info.Type != null && IsNumericSpecial(Kind(Bare(into)))) return "(" + JavaType(into) + ")(" + JavaType(Bare(into)) + ")(" + code + ")";
        var number = IsWhole(to) || to == SpecialType.System_Double || to == SpecialType.System_Single;
        return number && IsWhole(Kind(info.Type)) && JavaType(info.Type) != JavaType(info.ConvertedType) && !code.StartsWith("CsRuntime.unsigned(")
            ? "(" + JavaType(info.ConvertedType) + ")(" + code + ")" : code;
    }

    static SpecialType Kind(ITypeSymbol t) => t?.SpecialType ?? SpecialType.None;

    // Cuts a result to its C# type. byte and ushort are kept in an int, uint in a long.
    static string Fit(SpecialType type, string code)
    {
        switch (type)
        {
            case SpecialType.System_Byte: return "(int)((" + code + ") & 0xFF)";
            case SpecialType.System_UInt16: return "(int)((" + code + ") & 0xFFFF)";
            case SpecialType.System_UInt32: return "((" + code + ") & 0xFFFFFFFFL)";
            case SpecialType.System_SByte: return "(byte)(" + code + ")";
            case SpecialType.System_Int16: return "(short)(" + code + ")";
            case SpecialType.System_Char: return "(char)(" + code + ")";
            case SpecialType.System_Int32: return "(int)(" + code + ")";
        }
        return "(" + code + ")";
    }

    // ``left op right`` on whole numbers of the given C# type.
    static string Arithmetic(SpecialType type, string op, string left, string right)
    {
        var plain = "(" + left + " " + op + " " + right + ")";
        if (type == SpecialType.System_UInt32)
        {
            if (op == "<<") return Fit(type, left + " << ((" + right + ") & 31)");
            if (op == ">>") return "(" + left + " >> ((" + right + ") & 31))";
            if (op == "/") return "CsRuntime.idiv(" + left + ", " + right + ")";
            if (op == "%") return "CsRuntime.irem(" + left + ", " + right + ")";
            return op == "+" || op == "-" || op == "*" ? Fit(type, left + " " + op + " " + right) : plain;
        }
        if (type == SpecialType.System_UInt64)
        {
            if (op == ">>") return "(" + left + " >>> " + right + ")";
            if (op == "/") return "Long.divideUnsigned(" + left + ", " + right + ")";
            if (op == "%") return "Long.remainderUnsigned(" + left + ", " + right + ")";
            return plain;
        }
        if (type == SpecialType.System_Int32 || type == SpecialType.System_Int64)
        {
            if (op == "/") return "CsRuntime.idiv(" + left + ", " + right + ")";
            if (op == "%") return "CsRuntime.irem(" + left + ", " + right + ")";
        }
        return plain;
    }

    static bool IsWhole(SpecialType t) => t >= SpecialType.System_Char && t <= SpecialType.System_UInt64;
    static bool IsUnsignedSmall(SpecialType t) => t == SpecialType.System_Byte || t == SpecialType.System_UInt16 || t == SpecialType.System_UInt32;

    static string EmitCast(CastExpressionSyntax cast)
    {
        var to = Kind(_model.GetTypeInfo(cast.Type).Type);
        var from = Kind(_model.GetTypeInfo(cast.Expression).Type);
        var code = EmitExpr(cast.Expression);
        var fractional = from == SpecialType.System_Double || from == SpecialType.System_Single;
        var target = _model.GetTypeInfo(cast.Type).Type;
        var source = _model.GetTypeInfo(cast.Expression).Type;
        if (_model.GetSymbolInfo(cast).Symbol is IMethodSymbol own && own.MethodKind == MethodKind.Conversion && _userTypes.Contains(own.ContainingType))
            return SafeId(own.ContainingType.Name) + "." + OperatorName(own) + "(" + EmitExprForType(cast.Expression, own.Parameters[0].Type) + ")";
        if (source?.TypeKind == TypeKind.Enum && IsWhole(to)) return Fit(to, code + ".enumValue()");
        if (target?.TypeKind == TypeKind.Enum && IsWhole(from)) return JavaType(target) + ".of(" + code + ")";
        if (IsLifted(target) || IsLifted(source) && source != null && IsNumericSpecial(Kind(Bare(source))))
        {
            if (code == "null" || SymbolEqualityComparer.Default.Equals(target, source)) return "((" + JavaType(target, true) + ")" + code + ")";
            if (IsLifted(target) && !IsLifted(source) && source != null && source.IsValueType) return "((" + JavaType(target, true) + ")(" + JavaType(Bare(target)) + ")(" + code + "))";
            if (!IsLifted(target) && JavaType(target) == JavaType(Bare(source))) return "((" + JavaType(target) + ")" + code + ")";
            return Refuse(cast, "conversion of a nullable value " + cast);
        }
        if (IsChecked(cast) && IsWhole(to) && (IsWhole(from) || fractional || from == SpecialType.System_Decimal) && to != from)
        {
            var limits = new Dictionary<SpecialType, string> { [SpecialType.System_Int32] = "Integer.MIN_VALUE, Integer.MAX_VALUE", [SpecialType.System_Byte] = "0, 255", [SpecialType.System_SByte] = "-128, 127", [SpecialType.System_Int16] = "-32768, 32767",
                [SpecialType.System_UInt16] = "0, 65535", [SpecialType.System_Char] = "0, 65535", [SpecialType.System_UInt32] = "0, 4294967295L" };
            if (IsWhole(from) && from != SpecialType.System_UInt64 && (limits.ContainsKey(to) || to == SpecialType.System_Int64)) return to == SpecialType.System_Int64 ? "(long)(" + code + ")" : "(" + JavaType(target) + ")CsRuntime.inRange(" + code + ", " + limits[to] + ")";
            return Refuse(cast, "checked conversion " + cast);
        }
        if (to == SpecialType.System_UInt64 && fractional) _errors.Add(cast.GetLocation() + ": unsupported conversion of a floating-point number to ulong");
        if (from == SpecialType.System_UInt64 && (to == SpecialType.System_Double || to == SpecialType.System_Single))
            return "CsRuntime.unsigned(" + code + ")." + (to == SpecialType.System_Double ? "double" : "float") + "Value()";
        if (IsUnsignedSmall(to) && (IsWhole(from) || fractional)) return Fit(to, fractional ? "(long)(" + code + ")" : code);
        if (IsNumericSpecial(from) && IsNumericSpecial(to) && from != SpecialType.System_Decimal && JavaType(source) != JavaType(target) && MayBeBoxed(cast.Expression)) code = "(" + JavaType(source) + ")" + code;   // Java does not convert a Long to an int
        return "(" + JavaType(_model.GetTypeInfo(cast.Type).Type) + ")(" + code + ")";
    }

    /// <summary>``map[k]++`` and ``list[i]--``, whose element Java can only fetch and store.</summary>
    static string EmitElementStep(ExpressionSyntax whole, ExpressionSyntax target, string op, bool postfix)
    {
        if (!(target is ElementAccessExpressionSyntax at) || at.ArgumentList.Arguments.Count != 1 || !(_model.GetTypeInfo(at.Expression).Type is INamedTypeSymbol type) || _userTypes.Contains(type.OriginalDefinition as INamedTypeSymbol)) return null;
        var full = type.ConstructedFrom.ToDisplayString();
        var map = full.EndsWith("Dictionary<TKey, TValue>");
        if (!map && full != "System.Collections.Generic.List<T>" && full != "System.Collections.Generic.IList<T>") return null;
        var element = type.TypeArguments[map ? 1 : 0];
        var kind = Kind(element);
        if (IsChecked(whole) || kind != SpecialType.System_Int32 && kind != SpecialType.System_Int64 && kind != SpecialType.System_Double) return Refuse(whole, "update " + whole);
        var key = EmitExprForType(at.ArgumentList.Arguments[0].Expression, map ? type.TypeArguments[0] : _model.Compilation.GetSpecialType(SpecialType.System_Int32));
        return "CsRuntime." + (postfix && !(whole.Parent is ExpressionStatementSyntax || whole.Parent is ForStatementSyntax) ? "stepAfter" : "step") + "(" + EmitExpr(at.Expression) + ", " + key + ", x -> x " + op + " 1)";
    }

    // ``target op= value`` and ``target++`` where Java's own operator computes something else. Null where Java's is right.
    static string EmitUpdate(ExpressionSyntax whole, ExpressionSyntax target, string op, string value, SpecialType valueType, bool postfix)
    {
        while (target is ParenthesizedExpressionSyntax inner) target = inner.Expression;
        var type = _model.GetTypeInfo(target).Type;
        var kind = Kind(type);
        var property = _model.GetSymbolInfo(target).Symbol as IPropertySymbol;
        if (IsChecked(whole) && IsWhole(kind))
        {
            var place0 = EmitExpr(target);
            var plain = whole.Parent is ExpressionStatementSyntax || whole.Parent is ForStatementSyntax;
            if (property == null && plain && IsRepeatable(target) && (op == "+" || op == "-" || op == "*") && (kind == SpecialType.System_Int32 && valueType == kind || kind == SpecialType.System_Int64 && IsWhole(valueType) && valueType != SpecialType.System_UInt64))
                return place0 + " = CsRuntime." + (op == "+" ? "add" : op == "-" ? "sub" : "mul") + "Checked(" + place0 + ", " + value + ")";
            return Refuse(whole, "checked update " + whole);
        }
        if (property != null && (property.IsIndexer || !_userTypes.Contains(property.ContainingType))) property = null;
        var array = target as ElementAccessExpressionSyntax;
        if (array != null && !(_model.GetTypeInfo(array.Expression).Type is IArrayTypeSymbol)) return null;
        if (property == null && !IsUnsignedSmall(kind) && !(kind == SpecialType.System_UInt64 && (op == "/" || op == "%" || op == ">>"))
            && !(kind == SpecialType.System_Decimal) && !(kind == SpecialType.System_String)) return null;
        var receiver = (target as MemberAccessExpressionSyntax)?.Expression;
        var used = !(whole.Parent is ExpressionStatementSyntax || whole.Parent is ForStatementSyntax);
        var repeatable = array != null ? IsRepeatable(array.Expression) && IsRepeatable(array.ArgumentList.Arguments[0].Expression)
            : receiver == null || property != null && property.IsStatic || IsRepeatable(receiver) || _model.GetSymbolInfo(receiver).Symbol is ITypeSymbol;
        var known = IsWhole(kind) || kind == SpecialType.System_Double || kind == SpecialType.System_Single || kind == SpecialType.System_Decimal || kind == SpecialType.System_String && op == "+"
            || kind == SpecialType.System_Boolean;
        Tuple<string, string> through = null;   // the object of ``f(x).P += y``, evaluated once
        if (!repeatable && known && !used && property != null && receiver != null && !(receiver is BaseExpressionSyntax) && !property.IsStatic && !IsCopied(property.ContainingType)) through = Once(receiver);
        else if (!repeatable || !known || property != null && used)
        {
            _errors.Add(whole.GetLocation() + ": unsupported update " + whole);
            return "null";
        }
        var old = through != null ? through.Item2 + ".get_" + SafeId(property.Name) + "()" : EmitExpr(target);
        string result;
        if (kind == SpecialType.System_String) result = "(CsRuntime.str(" + old + ") + CsRuntime.str(" + value + "))";
        else if (kind == SpecialType.System_Decimal)
        {
            var name = new Dictionary<string, string> { ["+"] = "add", ["-"] = "sub", ["*"] = "mul", ["/"] = "div", ["%"] = "rem" }[op];
            result = "CsRuntime.CsDecimal." + name + "(" + old + ", " + (valueType == SpecialType.System_Decimal ? value : "CsRuntime.CsDecimal.of(" + value + ")") + ")";
        }
        else if (IsWhole(kind) && IsWhole(valueType))
        {
            // The operator works on the promoted type: int for the small ones, long when a uint meets a signed number.
            var wide = kind == SpecialType.System_UInt64 || kind == SpecialType.System_UInt32 || kind == SpecialType.System_Int64 ? kind : SpecialType.System_Int32;
            result = Arithmetic(wide, op, old, "(" + value + ")");
            if (kind != wide || kind == SpecialType.System_Int32) result = Fit(kind, result);
        }
        else if (kind == SpecialType.System_Double || kind == SpecialType.System_Single)
            result = "(" + (kind == SpecialType.System_Single ? "float" : "double") + ")(" + old + " " + op + " (" + value + "))";
        else if (kind == SpecialType.System_Boolean) result = "(" + old + " " + op + " (" + value + "))";
        else
        {
            _errors.Add(whole.GetLocation() + ": unsupported update " + whole);
            return "null";
        }
        if (property != null)
            return (through != null ? through.Item1 : property.IsStatic ? SafeId(property.ContainingType.Name) : receiver == null ? "this" : EmitExpr(receiver)) + ".set_" + SafeId(property.Name) + "(" + result + ")";
        var place = array != null ? EmitExpr(array.Expression) + "[" + EmitExpr(array.ArgumentList.Arguments[0].Expression) + "]" : old;
        if (array != null && kind == SpecialType.System_Byte) result = "(byte)(" + result + ")";
        var update = place + " = " + result;
        if (!used) return update;
        if (array != null && kind == SpecialType.System_Byte) update = "((" + update + ") & 0xFF)";
        return postfix ? Fit(kind, "(" + update + ") " + (op == "+" ? "-" : "+") + " 1") : "(" + update + ")";
    }

    static string EmitExpr(ExpressionSyntax e)
    {
        var code = EmitValue(e);
        if (e == null || e is ParenthesizedExpressionSyntax) return code;
        var info = _model.GetTypeInfo(e);
        if (IsCopied(info.Type) && !IsFresh(e) && IsStored(e)) code += ".copy()";
        var conversion = _model.GetConversion(e);
        if (conversion.IsUserDefined && conversion.MethodSymbol != null && _userTypes.Contains(conversion.MethodSymbol.ContainingType) && !(e is CastExpressionSyntax))
            return SafeId(conversion.MethodSymbol.ContainingType.Name) + "." + OperatorName(conversion.MethodSymbol) + "(" + code + ")";
        if (info.Type is IArrayTypeSymbol && info.ConvertedType is INamedTypeSymbol wanted && wanted.TypeKind == TypeKind.Interface && wanted.IsGenericType && e != _rawSequence) return AsSequence(e, code);
        if (Kind(info.Type) != SpecialType.System_UInt64) return code;
        switch (Kind(info.ConvertedType))
        {
            case SpecialType.System_Object: return "CsRuntime.unsigned(" + code + ")";
            case SpecialType.System_Double: return "CsRuntime.unsigned(" + code + ").doubleValue()";
            case SpecialType.System_Single: return "CsRuntime.unsigned(" + code + ").floatValue()";
            case SpecialType.System_Decimal: return "new java.math.BigDecimal(CsRuntime.unsigned(" + code + "))";
        }
        return code;
    }

    static string EmitValue(ExpressionSyntax e)
    {
        if (e == null) return "null";
        if (e is ParenthesizedExpressionSyntax p) return "(" + EmitExpr(p.Expression) + ")";
        if (e is LiteralExpressionSyntax lit) return EmitLiteral(lit);
        if (e is InterpolatedStringExpressionSyntax interp) return EmitInterpolated(interp);
        if (e is IdentifierNameSyntax id) return EmitIdentifier(id);
        if (e is ThisExpressionSyntax) return "this";
        if (e is BaseExpressionSyntax) return "super";
        if (e is PredefinedTypeSyntax pt) return pt.Keyword.Text;
        if (e is CastExpressionSyntax cast) return EmitCast(cast);
        if (e is DefaultExpressionSyntax def) return DefaultVal(_model.GetTypeInfo(def.Type).Type);
        if (e is GenericNameSyntax named) return SafeId(named.Identifier.Text);
        if (e is ThrowExpressionSyntax thrown) return "CsRuntime.raise(" + EmitExpr(thrown.Expression) + ")";
        if (e is TupleExpressionSyntax tuple)
        {
            var made = (_model.GetTypeInfo(tuple).ConvertedType ?? _model.GetTypeInfo(tuple).Type) as INamedTypeSymbol;
            if (made == null || !made.IsTupleType) made = _model.GetTypeInfo(tuple).Type as INamedTypeSymbol;
            return "new " + TupleType(made) + "<>(" + string.Join(", ", tuple.Arguments.Select((a, i) => EmitExprForType(a.Expression, made?.TupleElements[i].Type))) + ")";
        }
        if (e is WithExpressionSyntax with) return EmitWith(with);
        if (e is IsPatternExpressionSyntax test) return EmitIs(test);
        if (e is TypeOfExpressionSyntax tof) return JavaType(_model.GetTypeInfo(tof.Type).Type) + ".class";
        if (e is CheckedExpressionSyntax chk)
        {
            return "(" + EmitExpr(chk.Expression) + ")";
        }
        if (e is PrefixUnaryExpressionSyntax pre)
        {
            var ptInfo = _model.GetTypeInfo(pre.Operand).Type;
            var own = UserOperator(pre);
            if (own != null) return SafeId(own.ContainingType.Name) + "." + OperatorName(own) + "(" + EmitExpr(pre.Operand) + ")";
            if (pre.IsKind(SyntaxKind.IndexExpression) || pre.IsKind(SyntaxKind.AddressOfExpression) || pre.IsKind(SyntaxKind.PointerIndirectionExpression) || IsLifted(ptInfo) || ptInfo?.TypeKind == TypeKind.Enum)
            {
                _errors.Add(pre.GetLocation() + ": unsupported expression " + pre);
                return "null";
            }
            if (pre.OperatorToken.IsKind(SyntaxKind.MinusToken) && IsChecked(pre) && !(pre.Operand is LiteralExpressionSyntax) && IsWhole(Kind(_model.GetTypeInfo(pre).Type)))
                return "CsRuntime.subChecked(" + (Kind(_model.GetTypeInfo(pre).Type) == SpecialType.System_Int64 ? "0L" : "0") + ", " + EmitExpr(pre.Operand) + ")";            if (pre.OperatorToken.IsKind(SyntaxKind.MinusToken) && ptInfo?.SpecialType == SpecialType.System_Decimal)
                return "CsRuntime.CsDecimal.neg(" + EmitExpr(pre.Operand) + ")";
            if (pre.IsKind(SyntaxKind.PreIncrementExpression) || pre.IsKind(SyntaxKind.PreDecrementExpression))
            {
                var update = EmitUpdate(pre, pre.Operand, pre.OperatorToken.Text.Substring(1), "1", SpecialType.System_Int32, false);
                if (update != null) return update;
            }
            if (pre.IsKind(SyntaxKind.BitwiseNotExpression) && Kind(_model.GetTypeInfo(pre).Type) == SpecialType.System_UInt32)
                return Fit(SpecialType.System_UInt32, "~" + EmitExpr(pre.Operand));
            return pre.OperatorToken.Text + EmitExpr(pre.Operand);
        }
        if ((e is PostfixUnaryExpressionSyntax || e is PrefixUnaryExpressionSyntax) && e.Parent is ExpressionStatementSyntax
            && ((e as PostfixUnaryExpressionSyntax)?.Operand ?? ((PrefixUnaryExpressionSyntax)e).Operand) is MemberAccessExpressionSyntax cut && _model.GetSymbolInfo(cut).Symbol is IPropertySymbol size && size.Name == "Length" && size.ContainingType.ToDisplayString() == "System.Text.StringBuilder" && IsRepeatable(cut.Expression))
            return "CsRuntime.sbLength(" + EmitExpr(cut.Expression) + ", " + EmitExpr(cut) + (e.IsKind(SyntaxKind.PostDecrementExpression) || e.IsKind(SyntaxKind.PreDecrementExpression) ? " - 1)" : " + 1)");
        if (e is PostfixUnaryExpressionSyntax post)
        {
            if (post.OperatorToken.IsKind(SyntaxKind.ExclamationToken)) return EmitExpr(post.Operand);
            if (UserOperator(post) != null || IsLifted(_model.GetTypeInfo(post.Operand).Type) || _model.GetTypeInfo(post.Operand).Type?.TypeKind == TypeKind.Enum)
            {
                _errors.Add(post.GetLocation() + ": unsupported update " + post);
                return "null";
            }
            if (EmitElementStep(post, post.Operand, post.OperatorToken.Text.Substring(1), true) is string step) return step;
            var update = EmitUpdate(post, post.Operand, post.OperatorToken.Text.Substring(1), "1", SpecialType.System_Int32, true);
            return update ?? EmitExpr(post.Operand) + post.OperatorToken.Text;
        }
        if (e is ConditionalExpressionSyntax cond)
            return "(" + EmitExpr(cond.Condition) + " ? " + EmitArm(cond.WhenTrue) + " : " + EmitArm(cond.WhenFalse) + ")";
        if (e is BinaryExpressionSyntax bin) return EmitBinary(bin);
        if (e is AssignmentExpressionSyntax asg) return EmitAssign(asg);
        if (e is MemberAccessExpressionSyntax ma) return EmitMemberAccess(ma);
        if (e is ElementAccessExpressionSyntax ea) return EmitElementAccess(ea);
        if (e is InvocationExpressionSyntax inv) return EmitInvocation(inv);
        if (e is ObjectCreationExpressionSyntax oc) return EmitObjectCreation(oc);
        if (e is ImplicitObjectCreationExpressionSyntax ioc) return EmitImplicitObjectCreation(ioc);
        if (e is ArrayCreationExpressionSyntax ac) return EmitArrayCreation(ac);
        if (e is ImplicitArrayCreationExpressionSyntax iac) return EmitArrayOf(_model.GetTypeInfo(iac).Type, iac.Initializer);
        if (e is InitializerExpressionSyntax init && init.IsKind(SyntaxKind.ArrayInitializerExpression))
        {
            var initTy = _model.GetTypeInfo(init).ConvertedType ?? _model.GetTypeInfo(init).Type;
            if (initTy is IArrayTypeSymbol) return EmitArrayOf(initTy, init);
            return "{ " + string.Join(", ", init.Expressions.Select(EmitExpr)) + " }";
        }
        if (e is SimpleLambdaExpressionSyntax sl)
            return "(" + SafeId(sl.Parameter.Identifier.Text) + " -> " + EmitLambdaBody(sl, sl.Body) + ")";
        if (e is ParenthesizedLambdaExpressionSyntax pl)
            return "((" + string.Join(", ", pl.ParameterList.Parameters.Select((p, i) => SafeId(p.Identifier.Text) + (p.Identifier.Text == "_" && pl.ParameterList.Parameters.Count > 1 ? "" + i : ""))) + ") -> " + EmitLambdaBody(pl, pl.Body) + ")";
        if (e is SwitchExpressionSyntax sx) return EmitSwitchExpr(sx);
        if (e is ConditionalAccessExpressionSyntax ca)
        {
            var caVar = "_ca" + (++_tmp);
            var prev = _caVar;
            _caVar = caVar;
            var body = EmitExpr(ca.WhenNotNull);
            _caVar = prev;
            return (_model.GetTypeInfo(ca).Type?.SpecialType == SpecialType.System_Void ? "CsRuntime.ifSome(" : "CsRuntime.nullCond(") + EmitExpr(ca.Expression) + ", " + caVar + " -> " + body + ")";
        }
        if (e is MemberBindingExpressionSyntax mb)
        {
            var mSym = _model.GetSymbolInfo(mb).Symbol;
            var mName = mb.Name.Identifier.Text;
            var mOwner = mSym?.ContainingType?.ToDisplayString() ?? "";
            if (mOwner == "string" && mName == "Length") return _caVar + ".length()";
            if (mName == "Length" && mOwner == "System.Array") return _caVar + ".length";
            if (mName == "Count" && mOwner.StartsWith("System.Collections.Generic.")) return _caVar + ".size()";
            if (mSym is IPropertySymbol up && up.ContainingType != null && _userTypes.Contains(up.ContainingType))
                return _caVar + ".get_" + SafeId(mName) + "()";
            return _caVar + "." + SafeId(mName);
        }
        if (e is ElementBindingExpressionSyntax eb)
        {
            var idx = EmitExpr(eb.ArgumentList.Arguments[0].Expression);
            var parentTy = eb.Parent is ConditionalAccessExpressionSyntax pca ? _model.GetTypeInfo(pca.Expression).Type : null;
            if (parentTy?.SpecialType == SpecialType.System_String) return _caVar + ".charAt(" + idx + ")";
            if (parentTy != null && parentTy.ToDisplayString().StartsWith("System.Collections.Generic.List<")) return _caVar + ".get(" + idx + ")";
            if (parentTy != null && (parentTy.ToDisplayString().StartsWith("System.Collections.Generic.Dictionary<") || parentTy.ToDisplayString().StartsWith("System.Collections.Generic.SortedDictionary<")))
                return "CsRuntime.dictGet(" + _caVar + ", " + idx + ")";
            return _caVar + "[" + idx + "]";
        }
        if (e is DeclarationExpressionSyntax de && _model.GetDeclaredSymbol(de.Designation) is ILocalSymbol declared)
        {
            // ``out int n`` declares n before the statement.
            var before = "CsRuntime.CsRef<" + JavaType(declared.Type, true) + "> " + SafeId(declared.Name) + " = new CsRuntime.CsRef<>(" + BoxedDefault(declared.Type) + ");";
            if (!_hoist.Contains(before)) _hoist.Add(before);   // the statement may have been looked at twice
            return SafeId(declared.Name);
        }
        _errors.Add(e.GetLocation().ToString() + ": unsupported expression " + e.Kind());
        return "null";
    }

    static string EmitLambdaBody(LambdaExpressionSyntax lambda, CSharpSyntaxNode body)
    {
        var symbol = _model.GetSymbolInfo(lambda).Symbol as IMethodSymbol;
        if (symbol != null && (symbol.IsAsync || symbol.Parameters.Any(p => _boxedParams.Contains(p)))) _errors.Add(lambda.GetLocation() + ": unsupported lambda that is async or shares its parameter with another one");
        var hoist = _hoist;
        var label = _switchLabel;
        _hoist = new List<string>();
        _switchLabel = null;
        string code;
        if (body is BlockSyntax b) code = "{\n" + EmitBlockBody(b.Statements, "            ") + "        }";
        else
        {
            code = EmitExprForType((ExpressionSyntax)body, symbol != null && !symbol.ReturnsVoid ? symbol.ReturnType : null);
            if (_hoist.Count > 0) code = "{ " + string.Join(" ", _hoist) + (symbol != null && symbol.ReturnsVoid ? " " : " return ") + code + "; }";
        }
        _hoist = hoist;
        _switchLabel = label;
        return code;
    }

    static string EmitLiteral(LiteralExpressionSyntax lit)
    {
        if (lit.IsKind(SyntaxKind.NullLiteralExpression)) return "null";
        if (lit.IsKind(SyntaxKind.TrueLiteralExpression)) return "true";
        if (lit.IsKind(SyntaxKind.FalseLiteralExpression)) return "false";
        if (lit.IsKind(SyntaxKind.StringLiteralExpression)) return Json((string)lit.Token.Value);
        if (lit.IsKind(SyntaxKind.CharacterLiteralExpression)) return lit.Token.Text;
        if (lit.IsKind(SyntaxKind.DefaultLiteralExpression)) return BoxedDefault(_model.GetTypeInfo(lit).ConvertedType);
        if (lit.IsKind(SyntaxKind.NumericLiteralExpression) && (lit.Token.Text.EndsWith("m") || lit.Token.Text.EndsWith("M")))
            return "CsRuntime.CsDecimal.of(" + Json(lit.Token.Text.Substring(0, lit.Token.Text.Length - 1).Replace("_", "")) + ")";
        // C# picks the type of an integer literal from its size; Java needs an L for anything above int.
        var negated = lit.Parent is PrefixUnaryExpressionSyntax u && u.IsKind(SyntaxKind.UnaryMinusExpression) ? _model.GetTypeInfo(u).Type?.SpecialType : null;
        switch (lit.Token.Value)
        {
            case uint v: return v + (negated == SpecialType.System_Int32 ? "" : "L");
            case long v: return v + "L";
            case ulong v: return negated == SpecialType.System_Int64 ? v + "L" : unchecked((long)v) + "L";
        }
        return lit.Token.Text.Replace("_", "");
    }

    static string EmitInterpolated(InterpolatedStringExpressionSyntax interp)
    {
        var fmt = new StringBuilder();
        var args = new List<string>();
        var idx = 0;
        foreach (var part in interp.Contents)
        {
            if (part is InterpolatedStringTextSyntax txt)
            {
                // Some versions of Roslyn leave the doubled braces in the value, others do not.
                var text = txt.TextToken.ValueText;
                var doubled = text.Count(c => c == '{' || c == '}') == txt.TextToken.Text.Count(c => c == '{' || c == '}');
                fmt.Append(doubled ? text : text.Replace("{", "{{").Replace("}", "}}"));
            }
            else if (part is InterpolationSyntax i)
            {
                fmt.Append("{").Append(idx++);
                if (i.AlignmentClause != null)
                {
                    var width = _model.GetConstantValue(i.AlignmentClause.Value);
                    if (!width.HasValue) throw new NotSupportedException("interpolation alignment is not a constant: " + i);
                    fmt.Append(",").Append(width.Value);
                }
                if (i.FormatClause != null) fmt.Append(":").Append(i.FormatClause.FormatStringToken.ValueText);
                fmt.Append("}");
                var hole = EmitExpr(i.Expression);
                args.Add(Kind(_model.GetTypeInfo(i.Expression).Type) == SpecialType.System_UInt64 && !hole.StartsWith("CsRuntime.unsigned(") ? "CsRuntime.unsigned(" + hole + ")" : hole);
            }
        }
        return "CsRuntime.format(" + Json(fmt.ToString()) + (args.Count > 0 ? ", " + string.Join(", ", args) : "") + ")";
    }

    static string EmitIdentifier(IdentifierNameSyntax id)
    {
        var sym = _model.GetSymbolInfo(id).Symbol;
        if (sym is IPropertySymbol prop && prop.ContainingType != null && _userTypes.Contains(prop.ContainingType))
        {
            return (prop.IsStatic ? SafeId(prop.ContainingType.Name) + "." : "this.") + "get_" + SafeId(prop.Name) + "()";
        }
        if (sym is IParameterSymbol ps && (ps.RefKind == RefKind.Ref || ps.RefKind == RefKind.Out || _boxedParams.Contains(ps)))
        {
            return SafeId(id.Identifier.Text) + ".value";
        }
        if (sym is ILocalSymbol ls && _refOutLocals.Contains(ls))
        {
            return SafeId(id.Identifier.Text) + ".value";
        }
        if (sym is IMethodSymbol group && group.MethodKind != MethodKind.Constructor && !(id.Parent is InvocationExpressionSyntax) && !(id.Parent is MemberAccessExpressionSyntax))
        {
            if (!_userTypes.Contains(group.ContainingType)) _errors.Add(id.GetLocation() + ": unsupported method group " + id);
            return (group.IsStatic || group.MethodKind == MethodKind.LocalFunction ? SafeId(group.ContainingType.Name) : "this") + "::" + MethodName(group);
        }
        if (sym is IFieldSymbol member && member.IsStatic && member.ContainingType.TypeKind != TypeKind.Enum && _userTypes.Contains(member.ContainingType)
            && !SymbolEqualityComparer.Default.Equals(member.ContainingType, _model.GetEnclosingSymbol(id.SpanStart)?.ContainingType))
            return SafeId(member.ContainingType.Name) + "." + SafeId(member.Name);
        return SafeId(id.Identifier.Text);
    }

    static string EmitBinary(BinaryExpressionSyntax bin)
    {
        var op = bin.OperatorToken.Text;
        var lt = _model.GetTypeInfo(bin.Left).Type;
        var rt = _model.GetTypeInfo(bin.Right).Type;
        if (bin.IsKind(SyntaxKind.CoalesceExpression))
        {
            var kept = Once(bin.Left);
            return "(" + kept.Item1 + " != null ? " + kept.Item2 + " : " + EmitExprForType(bin.Right, _model.GetTypeInfo(bin).Type) + ")";
        }
        if (UserOperator(bin) is IMethodSymbol same && same.IsImplicitlyDeclared) return (bin.IsKind(SyntaxKind.EqualsExpression) ? "" : "!") + "Objects.equals(" + EmitExpr(bin.Left) + ", " + EmitExpr(bin.Right) + ")";   // of a record
        if (UserOperator(bin) is IMethodSymbol user)
            return SafeId(user.ContainingType.Name) + "." + OperatorName(user) + "(" + EmitExprForType(bin.Left, user.Parameters[0].Type) + ", " + EmitExprForType(bin.Right, user.Parameters[1].Type) + ")";
        if (bin.IsKind(SyntaxKind.AsExpression))
        {
            var target = TestedType(_model.GetTypeInfo(bin.Right).Type, bin);
            var kept = Once(bin.Left);
            return "((Object)" + kept.Item1 + " instanceof " + target + " ? (" + JavaType(_model.GetTypeInfo(bin.Right).Type, true) + ") " + kept.Item2 + " : null)";
        }
        if (bin.IsKind(SyntaxKind.IsExpression))
            return "((Object)(" + EmitExpr(bin.Left) + ") instanceof " + TestedType(_model.GetTypeInfo(bin.Right).Type, bin) + ")";
        if (bin.IsKind(SyntaxKind.AddExpression) && (lt?.SpecialType == SpecialType.System_String || rt?.SpecialType == SpecialType.System_String))
        {
            return "(CsRuntime.str(" + EmitExpr(bin.Left) + ") + CsRuntime.str(" + EmitExpr(bin.Right) + "))";
        }
        if ((bin.IsKind(SyntaxKind.EqualsExpression) || bin.IsKind(SyntaxKind.NotEqualsExpression)) &&
            lt?.SpecialType == SpecialType.System_String && rt?.SpecialType == SpecialType.System_String)
        {
            var eq = "Objects.equals(" + EmitExpr(bin.Left) + ", " + EmitExpr(bin.Right) + ")";
            return bin.IsKind(SyntaxKind.EqualsExpression) ? eq : "!" + eq;
        }
        var kind = Kind(_model.GetTypeInfo(bin).Type);
        var equality = op == "==" || op == "!=";
        if (lt?.TypeKind == TypeKind.Enum || rt?.TypeKind == TypeKind.Enum)
        {
            if (equality) return "(" + EmitExpr(bin.Left) + " " + op + " " + EmitExpr(bin.Right) + ")";
            if (kind == SpecialType.System_Boolean) return "(" + EmitExpr(bin.Left) + ".enumValue() " + op + " " + EmitExpr(bin.Right) + ".enumValue())";
            _errors.Add(bin.GetLocation() + ": unsupported arithmetic with an enum " + bin);
            return "null";
        }
        if (IsLifted(lt) || IsLifted(rt)) return EmitLifted(bin, op, equality);
        if (equality && (lt != null && lt.IsTupleType || rt != null && rt.IsTupleType)) return (op == "!=" ? "!" : "") + "Objects.equals(" + EmitExpr(bin.Left) + ", " + EmitExpr(bin.Right) + ")";
        if (equality && lt != null && rt != null && lt.IsValueType && rt.IsValueType && (IsNumericSpecial(Kind(lt)) || Kind(lt) == SpecialType.System_Boolean) && (IsNumericSpecial(Kind(rt)) || Kind(rt) == SpecialType.System_Boolean)
            && MayBeBoxed(bin.Left) && MayBeBoxed(bin.Right))
            return "((" + JavaType(lt) + ")" + EmitExpr(bin.Left) + " " + op + " " + EmitExpr(bin.Right) + ")";   // two objects would compare by identity
        if (IsChecked(bin) && (kind == SpecialType.System_Int32 || kind == SpecialType.System_Int64) && (op == "+" || op == "-" || op == "*"))
            return "CsRuntime." + (op == "+" ? "add" : op == "-" ? "sub" : "mul") + "Checked(" + EmitExpr(bin.Left) + ", " + EmitExpr(bin.Right) + ")";
        if (IsChecked(bin) && IsWhole(kind) && kind != SpecialType.System_Int32 && kind != SpecialType.System_Int64 && (op == "+" || op == "-" || op == "*")) _errors.Add(bin.GetLocation() + ": unsupported checked expression " + bin);
        if (IsWhole(kind) && IsWhole(Kind(lt)) && IsWhole(Kind(rt)))
            return Arithmetic(kind, op, EmitExpr(bin.Left), EmitExpr(bin.Right));
        if (kind == SpecialType.System_Boolean && Kind(_model.GetTypeInfo(bin.Left).ConvertedType) == SpecialType.System_UInt64 && op != "==" && op != "!=")
            return "(Long.compareUnsigned(" + EmitExpr(bin.Left) + ", " + EmitExpr(bin.Right) + ") " + op + " 0)";
        if (lt?.SpecialType == SpecialType.System_Decimal || rt?.SpecialType == SpecialType.System_Decimal)
        {
            var dl = lt?.SpecialType == SpecialType.System_Decimal ? EmitExpr(bin.Left) : "CsRuntime.CsDecimal.of(" + EmitExpr(bin.Left) + ")";
            var dr = rt?.SpecialType == SpecialType.System_Decimal ? EmitExpr(bin.Right) : "CsRuntime.CsDecimal.of(" + EmitExpr(bin.Right) + ")";
            if (bin.IsKind(SyntaxKind.AddExpression)) return "CsRuntime.CsDecimal.add(" + dl + ", " + dr + ")";
            if (bin.IsKind(SyntaxKind.SubtractExpression)) return "CsRuntime.CsDecimal.sub(" + dl + ", " + dr + ")";
            if (bin.IsKind(SyntaxKind.MultiplyExpression)) return "CsRuntime.CsDecimal.mul(" + dl + ", " + dr + ")";
            if (bin.IsKind(SyntaxKind.DivideExpression)) return "CsRuntime.CsDecimal.div(" + dl + ", " + dr + ")";
            if (bin.IsKind(SyntaxKind.ModuloExpression)) return "CsRuntime.CsDecimal.rem(" + dl + ", " + dr + ")";
            if (bin.IsKind(SyntaxKind.EqualsExpression)) return "CsRuntime.CsDecimal.eq(" + dl + ", " + dr + ")";
            if (bin.IsKind(SyntaxKind.NotEqualsExpression)) return "!CsRuntime.CsDecimal.eq(" + dl + ", " + dr + ")";
            if (bin.IsKind(SyntaxKind.LessThanExpression)) return "(CsRuntime.CsDecimal.compare(" + dl + ", " + dr + ") < 0)";
            if (bin.IsKind(SyntaxKind.LessThanOrEqualExpression)) return "(CsRuntime.CsDecimal.compare(" + dl + ", " + dr + ") <= 0)";
            if (bin.IsKind(SyntaxKind.GreaterThanExpression)) return "(CsRuntime.CsDecimal.compare(" + dl + ", " + dr + ") > 0)";
            if (bin.IsKind(SyntaxKind.GreaterThanOrEqualExpression)) return "(CsRuntime.CsDecimal.compare(" + dl + ", " + dr + ") >= 0)";
        }
        var ltName = lt?.ToDisplayString() ?? "";
        var rtName = rt?.ToDisplayString() ?? "";
        if (ltName == "System.Numerics.BigInteger" && rtName == "System.Numerics.BigInteger")
        {
            var bl = EmitExpr(bin.Left); var br = EmitExpr(bin.Right);
            if (bin.IsKind(SyntaxKind.AddExpression)) return bl + ".add(" + br + ")";
            if (bin.IsKind(SyntaxKind.SubtractExpression)) return bl + ".subtract(" + br + ")";
            if (bin.IsKind(SyntaxKind.MultiplyExpression)) return bl + ".multiply(" + br + ")";
            if (bin.IsKind(SyntaxKind.DivideExpression)) return bl + ".divide(" + br + ")";
            if (bin.IsKind(SyntaxKind.ModuloExpression)) return bl + ".remainder(" + br + ")";
            if (bin.IsKind(SyntaxKind.EqualsExpression)) return bl + ".equals(" + br + ")";
            if (bin.IsKind(SyntaxKind.NotEqualsExpression)) return "!" + bl + ".equals(" + br + ")";
            if (bin.IsKind(SyntaxKind.LessThanExpression)) return "(" + bl + ".compareTo(" + br + ") < 0)";
            if (bin.IsKind(SyntaxKind.GreaterThanExpression)) return "(" + bl + ".compareTo(" + br + ") > 0)";
        }
        if (ltName == "System.DateTime" && rtName == "System.DateTime" && bin.IsKind(SyntaxKind.SubtractExpression))
            return EmitExpr(bin.Left) + ".subtract(" + EmitExpr(bin.Right) + ")";
        if (ltName == "System.DateTime" && rtName == "System.TimeSpan" && bin.IsKind(SyntaxKind.AddExpression))
            return EmitExpr(bin.Left) + ".add(" + EmitExpr(bin.Right) + ")";
        return "(" + EmitExpr(bin.Left) + " " + op + " " + EmitExpr(bin.Right) + ")";
    }

    static string EmitAssign(AssignmentExpressionSyntax asg)
    {
        var lSym = _model.GetSymbolInfo(asg.Left).Symbol;
        var text = asg.Left is ElementAccessExpressionSyntax spot ? spot.Expression : (asg.Left as MemberAccessExpressionSyntax)?.Expression;
        if (lSym is IPropertySymbol changedText && text != null && changedText.ContainingType.ToDisplayString() == "System.Text.StringBuilder")
        {
            if (!(asg.Parent is ExpressionStatementSyntax) || !asg.IsKind(SyntaxKind.SimpleAssignmentExpression) && !(changedText.Name == "Length" && IsRepeatable(text) && (asg.OperatorToken.Text == "-=" || asg.OperatorToken.Text == "+="))) return Refuse(asg, "update of a StringBuilder " + asg);
            var held = EmitExpr(text);
            var amount = EmitExpr(asg.Right);
            if (changedText.Name == "Length") return "CsRuntime.sbLength(" + held + ", " + (asg.OperatorToken.Text == "=" ? amount : held + ".length() " + asg.OperatorToken.Text[0] + " (" + amount + ")") + ")";
            if (changedText.IsIndexer) return "CsRuntime.sbSet(" + held + ", " + EmitExpr(((ElementAccessExpressionSyntax)asg.Left).ArgumentList.Arguments[0].Expression) + ", " + amount + ")";
        }
        if (asg.Left is TupleExpressionSyntax || asg.Left is DeclarationExpressionSyntax)
        {
            _errors.Add(asg.GetLocation() + ": unsupported assignment " + asg);
            return "null";
        }
        var rhs = EmitExprForType(asg.Right, _model.GetTypeInfo(asg.Left).Type);
        if (asg.Left is IdentifierNameSyntax blank && blank.Identifier.Text == "_" && lSym is IDiscardSymbol) return asg.Parent is ExpressionStatementSyntax ? "CsRuntime.yes(" + rhs + ")" : rhs;
        if (asg.IsKind(SyntaxKind.AddAssignmentExpression) && asg.Parent is ExpressionStatementSyntax && _model.GetTypeInfo(asg.Left).Type is INamedTypeSymbol action && action.ToDisplayString().StartsWith("System.Action")
            && (lSym is IEventSymbol || lSym is ILocalSymbol || lSym is IFieldSymbol) && (asg.Left is IdentifierNameSyntax || asg.Left is MemberAccessExpressionSyntax at0 && (IsRepeatable(at0.Expression) || lSym.IsStatic)) && (!(lSym is IEventSymbol) || _userTypes.Contains(lSym.ContainingType)))
        {
            var actions = asg.Left is MemberAccessExpressionSyntax on0 && lSym is IEventSymbol ? (lSym.IsStatic ? SafeId(lSym.ContainingType.Name) : EmitExpr(on0.Expression)) + "." + SafeId(lSym.Name) : EmitExpr(asg.Left);
            return actions + " = CsRuntime.combine(" + actions + ", " + rhs + ")";
        }
        if (lSym is IEventSymbol || _model.GetTypeInfo(asg.Left).Type?.TypeKind == TypeKind.Delegate && !asg.IsKind(SyntaxKind.SimpleAssignmentExpression))
        {
            _errors.Add(asg.GetLocation() + ": unsupported combination of delegates " + asg);
            return "null";
        }
        if (asg.IsKind(SyntaxKind.CoalesceAssignmentExpression) && (IsRepeatable(asg.Left) || lSym is IPropertySymbol auto && _userTypes.Contains(auto.ContainingType) && !auto.IsIndexer && (asg.Left is IdentifierNameSyntax || asg.Left is MemberAccessExpressionSyntax through && IsRepeatable(through.Expression))) && asg.Parent is ExpressionStatementSyntax)
        {
            var place = EmitExpr(asg.Left);
            if (lSym is IPropertySymbol) return "if (" + place + " == null) " + place.Substring(0, place.Length - "()".Length).Replace("get_" + SafeId(lSym.Name), "set_" + SafeId(lSym.Name)) + "(" + rhs + ")";
            return "if (" + place + " == null) " + place + " = " + rhs;
        }
        if (asg.IsKind(SyntaxKind.CoalesceAssignmentExpression))
        {
            _errors.Add(asg.GetLocation() + ": unsupported assignment " + asg);
            return "null";
        }
        if (lSym is IPropertySymbol item && item.IsIndexer && _userTypes.Contains(item.ContainingType) && asg.Left is ElementAccessExpressionSyntax slot)
        {
            var keys = slot.ArgumentList.Arguments;
            var on = EmitExpr(slot.Expression);
            var at = string.Join(", ", keys.Select((a, i) => EmitExprForType(a.Expression, item.Parameters[i].Type)));
            var stored = rhs;
            if (!asg.IsKind(SyntaxKind.SimpleAssignmentExpression))
            {
                var how = asg.OperatorToken.Text.Substring(0, asg.OperatorToken.Text.Length - 1);
                if (!IsRepeatable(slot.Expression) || !keys.All(a => IsRepeatable(a.Expression)) || !(Kind(item.Type) == SpecialType.System_Int32 || Kind(item.Type) == SpecialType.System_Int64 || Kind(item.Type) == SpecialType.System_Double) || IsChecked(asg))
                    _errors.Add(asg.GetLocation() + ": unsupported update " + asg);
                var old = on + ".get" + Item(item) + "(" + at + ")";
                stored = Kind(item.Type) == SpecialType.System_Double ? "(" + old + " " + how + " " + rhs + ")" : Arithmetic(Kind(item.Type), how, old, rhs);
            }
            if (!(asg.Parent is ExpressionStatementSyntax)) _errors.Add(asg.GetLocation() + ": unsupported value of an assignment to an indexer " + asg);
            return on + ".set" + Item(item) + "(" + at + ", " + stored + ")";
        }
        if (!asg.IsKind(SyntaxKind.SimpleAssignmentExpression) && UserOperator(asg) is IMethodSymbol user)
        {
            var place = EmitExpr(asg.Left);
            if (!IsRepeatable(asg.Left)) _errors.Add(asg.GetLocation() + ": unsupported update " + asg);
            return place + " = " + SafeId(user.ContainingType.Name) + "." + OperatorName(user) + "(" + place + ", " + EmitExprForType(asg.Right, user.Parameters[1].Type) + ")";
        }
        if (!asg.IsKind(SyntaxKind.SimpleAssignmentExpression))
        {
            var changed = _model.GetTypeInfo(asg.Left).Type;
            if (IsLifted(changed) || changed?.TypeKind == TypeKind.Enum)
            {
                _errors.Add(asg.GetLocation() + ": unsupported update " + asg);
                return "null";
            }
            var update = EmitUpdate(asg, asg.Left, asg.OperatorToken.Text.Substring(0, asg.OperatorToken.Text.Length - 1), rhs, Kind(_model.GetTypeInfo(asg.Right).Type), false);
            if (update != null) return update;
        }
        if (asg.Left is ElementAccessExpressionSyntax cell && (_model.GetTypeInfo(cell.Expression).Type as IArrayTypeSymbol)?.ElementType.SpecialType == SpecialType.System_Byte)
        {
            var stored = EmitExpr(cell.Expression) + "[" + EmitExpr(cell.ArgumentList.Arguments[0].Expression) + "] = (byte)(" + rhs + ")";
            return asg.Parent is ExpressionStatementSyntax ? stored : "((" + stored + ") & 0xFF)";
        }
        if (asg.Left is IdentifierNameSyntax id && lSym is IPropertySymbol iprop && _userTypes.Contains(iprop.ContainingType))
        {
            var target = iprop.IsStatic ? SafeId(iprop.ContainingType.Name) : "this";
            if (iprop.SetMethod == null) return target + "._prop_" + SafeId(iprop.Name) + " = " + rhs;   // in the constructor
            if (!(asg.Parent is ExpressionStatementSyntax || asg.Parent is LambdaExpressionSyntax || asg.Parent is ArrowExpressionClauseSyntax || asg.Parent is ForStatementSyntax)) _errors.Add(asg.GetLocation() + ": unsupported value of an assignment to a property " + asg);
            return target + ".set_" + SafeId(iprop.Name) + "(" + rhs + ")";
        }
        if (asg.Left is MemberAccessExpressionSyntax ma && lSym is IPropertySymbol prop && _userTypes.Contains(prop.ContainingType))
        {
            var target = prop.IsStatic ? SafeId(prop.ContainingType.Name) : EmitExpr(ma.Expression);
            if (prop.SetMethod == null) return target + "._prop_" + SafeId(prop.Name) + " = " + rhs;
            if (!(asg.Parent is ExpressionStatementSyntax || asg.Parent is LambdaExpressionSyntax || asg.Parent is ArrowExpressionClauseSyntax || asg.Parent is ForStatementSyntax)) _errors.Add(asg.GetLocation() + ": unsupported value of an assignment to a property " + asg);
            return target + ".set_" + SafeId(prop.Name) + "(" + rhs + ")";
        }
        if (asg.Left is ElementAccessExpressionSyntax ea)
        {
            var ty = _model.GetTypeInfo(ea.Expression).Type as INamedTypeSymbol;
            var full = ty?.ConstructedFrom.ToDisplayString() ?? "";
            var isDict = full == "System.Collections.Generic.Dictionary<TKey, TValue>" || full == "System.Collections.Generic.SortedDictionary<TKey, TValue>" || full == "System.Collections.Generic.IDictionary<TKey, TValue>";
            var isList = full == "System.Collections.Generic.List<T>" || full == "System.Collections.Generic.IList<T>";
            if ((isDict || isList) && !asg.IsKind(SyntaxKind.SimpleAssignmentExpression))
                return EmitCompoundElementAssign(asg, ea, ty.TypeArguments[isDict ? 1 : 0], isDict);
            if (isDict)
                return Stored(asg, "put", EmitExpr(ea.Expression), EmitExprForType(ea.ArgumentList.Arguments[0].Expression, ty.TypeArguments[0]), EmitExprForType(asg.Right, ty.TypeArguments[1]));
            if (isList)
                return Stored(asg, "set", EmitExpr(ea.Expression), EmitExpr(ea.ArgumentList.Arguments[0].Expression), EmitExprForType(asg.Right, ty.TypeArguments[0]));
        }
        return EmitExpr(asg.Left) + " " + asg.OperatorToken.Text + " " + rhs;
    }

    /// <summary>``xs[i] = v``. Where its value is used, that is v; Java's put and set return what was there before.</summary>
    static string Stored(AssignmentExpressionSyntax whole, string how, string into, string at, string value)
        => whole.Parent is ExpressionStatementSyntax || whole.Parent is ForStatementSyntax ? into + "." + how + "(" + at + ", " + value + ")" : "CsRuntime." + how + "(" + into + ", " + at + ", " + value + ")";

    // ``xs[i] op= v`` on a List or Dictionary reads, computes and stores. The receiver and index
    // are written twice, so only forms without side effects are accepted; others are rejected.
    static string EmitCompoundElementAssign(AssignmentExpressionSyntax asg, ElementAccessExpressionSyntax ea, ITypeSymbol elemTy, bool isDict)
    {
        var index = ea.ArgumentList.Arguments[0].Expression;
        var op = asg.OperatorToken.Text.Substring(0, asg.OperatorToken.Text.Length - 1);
        var st = elemTy.SpecialType;
        var integral = st == SpecialType.System_Int32 || st == SpecialType.System_Int64;
        var numeric = integral || st == SpecialType.System_Double;
        var text = st == SpecialType.System_String && op == "+";
        if (!IsRepeatable(ea.Expression) || !IsRepeatable(index) ||
            !(text || (numeric && (op == "+" || op == "-" || op == "*" || op == "/" || op == "%"))))
        {
            _errors.Add(asg.GetLocation().ToString() + ": unsupported compound assignment to a collection element " + asg);
            return "null";
        }
        var recv = EmitExpr(ea.Expression);
        var key = isDict
            ? EmitExprForType(index, ((INamedTypeSymbol)_model.GetTypeInfo(ea.Expression).Type).TypeArguments[0])
            : EmitExpr(index);
        var old = isDict ? "CsRuntime.dictGet(" + recv + ", " + key + ")" : recv + ".get(" + key + ")";
        string value;
        if (text) value = "(CsRuntime.str(" + old + ") + CsRuntime.str(" + EmitExpr(asg.Right) + "))";
        else
        {
            var rhs = EmitExprForType(asg.Right, elemTy);
            if (integral && op == "/") value = "CsRuntime.idiv(" + old + ", " + rhs + ")";
            else if (integral && op == "%") value = "CsRuntime.irem(" + old + ", " + rhs + ")";
            else value = "(" + old + " " + op + " (" + rhs + "))";
        }
        return Stored(asg, isDict ? "put" : "set", recv, key, value);
    }

    static bool IsRepeatable(ExpressionSyntax e)
    {
        if (e is ParenthesizedExpressionSyntax p) return IsRepeatable(p.Expression);
        if (e is LiteralExpressionSyntax || e is ThisExpressionSyntax) return true;
        if (e is BinaryExpressionSyntax b) return IsRepeatable(b.Left) && IsRepeatable(b.Right);
        var sym = _model.GetSymbolInfo(e).Symbol;
        if (e is IdentifierNameSyntax) return sym is ILocalSymbol || sym is IParameterSymbol || sym is IFieldSymbol;
        return e is MemberAccessExpressionSyntax m && sym is IFieldSymbol && (sym.IsStatic || IsRepeatable(m.Expression));
    }

    static string EmitMemberAccess(MemberAccessExpressionSyntax ma)
    {
        var sym = _model.GetSymbolInfo(ma).Symbol;
        var obj = EmitExpr(ma.Expression);
        var nm = ma.Name.Identifier.Text;
        var owner = sym?.ContainingType;
        var ownerName = owner?.ToDisplayString() ?? "";

        if (sym is IFieldSymbol fs && fs.ContainingType.TypeKind == TypeKind.Enum)
        {
            if (fs.ContainingType.ToDisplayString() == "System.StringSplitOptions")
            {
                if (nm == "TrimEntries") _errors.Add(ma.GetLocation() + ": unsupported StringSplitOptions.TrimEntries");
                return nm == "RemoveEmptyEntries" ? "CsRuntime.CsStringSplitOptions.REMOVE_EMPTY_ENTRIES" : "CsRuntime.CsStringSplitOptions.NONE";
            }
            if (fs.ContainingType.ToDisplayString() == "System.MidpointRounding")
                return "CsRuntime.CsMidpointRounding." + SafeId(nm);
            if (!_userTypes.Contains(fs.ContainingType) && fs.ContainingType.ToDisplayString() != "System.StringComparison") _errors.Add(ma.GetLocation() + ": unsupported enum " + fs.ContainingType);
            return SafeId(fs.ContainingType.Name) + "." + SafeId(nm);
        }
        if (sym is IFieldSymbol part && owner != null && owner.IsTupleType) return obj + "." + (part.CorrespondingTupleField ?? part).Name;
        if (sym is IMethodSymbol group && !(ma.Parent is InvocationExpressionSyntax call && call.Expression == ma))
        {
            if (!_userTypes.Contains(group.ContainingType)) _errors.Add(ma.GetLocation() + ": unsupported method group " + ma);
            return (group.IsStatic ? SafeId(group.ContainingType.Name) : obj) + "::" + MethodName(group);
        }
        if (nm == "Count" && ownerName.StartsWith("System.Collections.ObjectModel.ReadOnlyCollection<")) return obj + ".size()";
        if (sym is IPropertySymbol && TaskOwner(sym) != null) return (sym.IsStatic ? "CsRuntime.Cs" + (IsTask(owner) ? "Task" : owner.Name) : obj) + ".get_" + nm + "()";
        if (nm == "Current" && sym is IPropertySymbol && owner != null && !_userTypes.Contains(owner.OriginalDefinition) && _model.GetTypeInfo(ma.Expression).Type is ITypeSymbol walker && IsEnumerator(walker))
        {
            var element = ((IPropertySymbol)sym).Type;
            return element.IsValueType && !IsLifted(element) ? "CsRuntime.current(" + obj + ", " + BoxedDefault(element) + ")" : obj + ".get_Current()";
        }
        if (IsException(owner) && !_userTypes.Contains(owner))
        {
            if (nm == "Message") return obj + (ownerName == "System.Exception" && _model.GetTypeInfo(ma.Expression).Type is INamedTypeSymbol thrown && !_userTypes.Contains(thrown) && !_userTypes.Any(t => IsException(t)) ? ".getMessage()" : ".get_Message()");
            if (nm == "InnerException") return obj + ".get_InnerException()";
            if (nm == "InnerExceptions" && ownerName == "System.AggregateException") return obj + ".get_InnerExceptions()";
        }
        if (nm == "Name" && ma.Expression is InvocationExpressionSyntax asked && asked.Expression is MemberAccessExpressionSyntax of && of.Name.Identifier.Text == "GetType" && _model.GetTypeInfo(of.Expression).Type is INamedTypeSymbol known
            && (IsException(known) || _userTypes.Contains(known) && !known.IsGenericType)) return "CsRuntime.typeName(" + EmitExpr(of.Expression) + ")";
        if (ownerName == "System.Math" && nm == "PI") return "CsRuntime.CsMath.PI";
        if (ownerName == "System.Math" && nm == "E") return "CsRuntime.CsMath.E";
        if (ownerName == "int" && nm == "MaxValue") return "Integer.MAX_VALUE";
        if (ownerName == "int" && nm == "MinValue") return "Integer.MIN_VALUE";
        if (ownerName == "long" && nm == "MaxValue") return "Long.MAX_VALUE";
        if (ownerName == "long" && nm == "MinValue") return "Long.MIN_VALUE";
        if (ownerName == "string" && nm == "Length") return obj + ".length()";
        if (ownerName == "string" && nm == "Empty") return "\"\"";
        if (sym is IPropertySymbol p && p.ContainingType != null && p.ContainingType.OriginalDefinition.SpecialType == SpecialType.System_Nullable_T)
        {
            if (nm == "HasValue") return "(" + obj + " != null)";
            if (nm == "Value") return obj;
        }
        if (nm == "Length" && _model.GetTypeInfo(ma.Expression).Type is IArrayTypeSymbol row) return row.Rank == 1 ? obj + ".length" : "(" + string.Join(" * ", Enumerable.Range(0, row.Rank).Select(d => "CsRuntime.dimension(" + obj + ", " + d + ")")) + ")";
        if (nm == "Count" && (ownerName.StartsWith("System.Collections.Generic."))) return obj + ".size()";
        if (nm == "Key" && ownerName.StartsWith("System.Collections.Generic.KeyValuePair<")) return obj + ".getKey()";
        if (nm == "Value" && ownerName.StartsWith("System.Collections.Generic.KeyValuePair<")) return obj + ".getValue()";
        if (nm == "Keys" && new[] { "Dictionary<", "SortedDictionary<", "IDictionary<", "IReadOnlyDictionary<" }.Any(d => ownerName.StartsWith("System.Collections.Generic." + d))) return obj + ".keySet()";
        if (nm == "Values" && new[] { "Dictionary<", "SortedDictionary<", "IDictionary<", "IReadOnlyDictionary<" }.Any(d => ownerName.StartsWith("System.Collections.Generic." + d))) return obj + ".values()";
        if (sym is IPropertySymbol up && up.ContainingType != null && _userTypes.Contains(up.ContainingType))
            return (up.IsStatic ? SafeId(up.ContainingType.Name) : obj) + ".get_" + SafeId(nm) + "()";
        if (ownerName == "System.Text.StringBuilder" && nm == "Length") return obj + ".length()";
        if (ownerName == "System.Exception" && nm == "Message") return obj + ".getMessage()";
        if (ownerName == "System.ArgumentException" && nm == "ParamName") return obj + ".get_ParamName()";
        if (ownerName.StartsWith("System.Linq.ILookup<") && nm == "Count") return obj + ".size()";
        if (ownerName == "System.Text.Encoding" && nm == "UTF8") return "CsRuntime.CsEncoding.UTF8";
        if (ownerName == "System.Text.Encoding" && nm == "ASCII") return "CsRuntime.CsEncoding.ASCII";
        if (ownerName == "System.Text.Encoding" && nm == "Latin1") return "CsRuntime.CsEncoding.LATIN1";
        if (ownerName == "System.Guid" && nm == "Empty") return "CsRuntime.CsGuid.EMPTY";
        if (ownerName == "System.Text.RegularExpressions.Capture" && new[] { "Value", "Index", "Length" }.Contains(nm)) return obj + ".get_" + nm + "()";
        if (ownerName == "System.Text.RegularExpressions.Group" && nm == "Value") return obj + ".get_Value()";
        if (ownerName == "System.Text.RegularExpressions.Group" && nm == "Length") return obj + ".get_Length()";
        if (ownerName == "System.Text.RegularExpressions.Group" && (nm == "Success" || nm == "Index")) return obj + ".get_" + nm + "()";
        if (ownerName == "System.Text.RegularExpressions.Match" && new[] { "Success", "Value", "Index", "Length" }.Contains(nm)) return obj + ".get_" + nm + "()";
        if (ownerName == "System.Linq.IGrouping" || ownerName.StartsWith("System.Linq.IGrouping<")) { if (nm == "Key") return obj + ".get_Key()"; }
        if (ownerName == "System.DateTime" && new[] { "Year", "Month", "Day", "Hour", "Minute", "Second", "DayOfWeek" }.Contains(nm)) return obj + ".get_" + nm + "()";
        if (ownerName == "System.TimeSpan" && new[] { "TotalSeconds", "TotalMilliseconds", "TotalMinutes", "TotalHours", "TotalDays", "Days", "Hours", "Minutes", "Seconds" }.Contains(nm)) return obj + ".get_" + nm + "()";
        if (owner != null && !_userTypes.Contains(owner) && (sym is IPropertySymbol || sym is IFieldSymbol))
        {
            if (sym is IFieldSymbol number && number.HasConstantValue)
            {
                switch (number.ConstantValue)
                {
                    case byte _: case ushort _: case sbyte _: case short _: case int _: return Convert.ToInt32(number.ConstantValue).ToString();
                    case uint u: return u + "L";
                    case long l: return l == long.MinValue ? "Long.MIN_VALUE" : l + "L";
                    case ulong u: return unchecked((long)u) + "L";
                }
                var box = number.Type.SpecialType == SpecialType.System_Single ? "Float" : "Double";
                if (number.ConstantValue is double || number.ConstantValue is float)
                {
                    var v = Convert.ToDouble(number.ConstantValue);
                    if (double.IsNaN(v)) return box + ".NaN";
                    if (double.IsInfinity(v)) return box + (v > 0 ? ".POSITIVE_INFINITY" : ".NEGATIVE_INFINITY");
                    if (nm == "MaxValue") return box + ".MAX_VALUE";
                    if (nm == "MinValue") return "(-" + box + ".MAX_VALUE)";
                    if (nm == "Epsilon") return box + ".MIN_VALUE";
                }
            }
            if (ownerName == "System.Environment" && nm == "NewLine") return "System.lineSeparator()";
            var trapKey = ownerName + "#" + nm;
            _traps[trapKey] = "unmapped .NET BCL member";
            return "CsRuntime." + TrapType((sym as IPropertySymbol)?.Type ?? (sym as IFieldSymbol)?.Type) + "trap(" + Json(trapKey) + ")";
        }
        return obj + "." + SafeId(nm);
    }

    static string EmitElementAccess(ElementAccessExpressionSyntax ea)
    {
        var ty = _model.GetTypeInfo(ea.Expression).Type;
        var obj = EmitExpr(ea.Expression);
        var first = ea.ArgumentList.Arguments[0].Expression;
        if (first is RangeExpressionSyntax || first is PrefixUnaryExpressionSyntax hat && hat.IsKind(SyntaxKind.IndexExpression)) return EmitSlice(ea, obj, first);
        if (_model.GetSymbolInfo(ea).Symbol is IPropertySymbol own && own.IsIndexer && _userTypes.Contains(own.ContainingType))
            return obj + ".get" + Item(own) + "(" + string.Join(", ", ea.ArgumentList.Arguments.Select((a, i) => EmitExprForType(a.Expression, own.Parameters[i].Type))) + ")";
        if (ea.ArgumentList.Arguments.Count > 1) return obj + string.Concat(ea.ArgumentList.Arguments.Select(a => "[" + EmitExpr(a.Expression) + "]"));
        var idx = EmitExpr(first);
        if (ty?.SpecialType == SpecialType.System_String) return obj + ".charAt(" + idx + ")";
        if (ty != null && ty.ToDisplayString().StartsWith("System.Collections.Generic.List<")) return obj + ".get(" + idx + ")";
        if (ty != null && ty.ToDisplayString().StartsWith("System.Collections.Generic.Dictionary<")) return "CsRuntime.dictGet(" + obj + ", " + idx + ")";
        if (ty != null && new[] { "SortedDictionary<", "IDictionary<", "IReadOnlyDictionary<" }.Any(d => ty.ToDisplayString().StartsWith("System.Collections.Generic." + d))) return "CsRuntime.dictGet(" + obj + ", " + idx + ")";
        if (ea.Expression is MemberAccessExpressionSyntax gma && gma.Name.Identifier.Text == "Groups")
            return EmitExpr(gma.Expression) + ".groupAt(" + idx + ")";
        if (ty != null && ty.ToDisplayString().StartsWith("System.Linq.ILookup<")) return obj + ".at(" + idx + ")";
        if (IsMaybeValue((ty as IArrayTypeSymbol)?.ElementType) && !IsPlace(ea)) return "CsRuntime.item(" + obj + ", " + idx + ")";
        if (ty != null && (ty.ToDisplayString().StartsWith("System.Collections.Generic.IReadOnlyList<") || ty.ToDisplayString().StartsWith("System.Collections.Generic.IList<") || ty.ToDisplayString().StartsWith("System.Collections.ObjectModel.ReadOnlyCollection<"))) return obj + ".get(" + idx + ")";
        return (ty as IArrayTypeSymbol)?.ElementType.SpecialType == SpecialType.System_Byte ? "(" + obj + "[" + idx + "] & 0xFF)" : obj + "[" + idx + "]";
    }

    /// <summary>A type parameter that may stand for int and the like, whose default is not null.</summary>
    static bool IsMaybeValue(ITypeSymbol t) => t is ITypeParameterSymbol p && !p.IsReferenceType;
    static bool IsPlace(ExpressionSyntax e)
    {
        SyntaxNode n = e;
        while (n.Parent is ArgumentSyntax a && a.Parent is TupleExpressionSyntax || n.Parent is TupleExpressionSyntax) n = n.Parent;
        return n.Parent is AssignmentExpressionSyntax set && set.Left == n || n.Parent is ArgumentSyntax by && !by.RefKindKeyword.IsKind(SyntaxKind.None);
    }

    static string EmitInvocation(InvocationExpressionSyntax inv)
    {
        var sym = _model.GetSymbolInfo(inv).Symbol as IMethodSymbol;
        // these write their arguments themselves: twice each would double with every lambda in a lambda
        if (sym != null && sym.IsStatic && IsLowered(sym) && sym.ContainingType.Name == "Tasks") return EmitLoweredTask(sym, inv.ArgumentList.Arguments.Select((a, i) => a.Expression is LambdaExpressionSyntax || !(sym.Parameters[i].Type is INamedTypeSymbol to && IsSequence(to)) ? EmitExprForType(a.Expression, sym.Parameters[i].Type) : Sequence(a.Expression)).ToList());
        if (sym != null && EmitTaskCall(inv, sym) is string task) return task;
        if (sym?.ContainingType?.ToDisplayString() == "System.Threading.Interlocked" && EmitInterlocked(inv, sym) is string alone) return alone;
        if (sym != null && sym.IsStatic && IsLowered(sym)) return "CsRuntime.<" + JavaType(sym.TypeArguments[0], true) + ">" + (sym.Name == "Of" ? "iterate" : sym.Name == "One" ? "iterateOnce" : "walk") + "(" + (sym.Name == "Over" ? Sequence(inv.ArgumentList.Arguments[0].Expression) : EmitExpr(inv.ArgumentList.Arguments[0].Expression)) + ")";
        var args = Arguments(inv.ArgumentList, sym, inv);

        if (sym == null && _model.GetConstantValue(inv).Value is string constant) return Json(constant);   // nameof
        if (sym == null)
        {
            _errors.Add(inv.GetLocation().ToString() + ": unresolved invocation " + inv);
            return "null";
        }

        // Extension method resolved via Roslyn ReducedFrom!
        if (sym.IsExtensionMethod && sym.ReducedFrom != null && inv.Expression is MemberAccessExpressionSyntax ema)
        {
            var extOwner = sym.ContainingType.ToDisplayString();
            var recv = EmitExpr(ema.Expression);
            if (extOwner == "System.Collections.Generic.CollectionExtensions" && sym.Name == "GetValueOrDefault")
            {
                var of = sym.TypeArguments;
                return "CsRuntime.dictOr(" + recv + ", " + EmitExprForType(inv.ArgumentList.Arguments[0].Expression, of[0]) + ", " + (args.Count > 1 ? EmitExprForType(inv.ArgumentList.Arguments[1].Expression, of[1]) : BoxedDefault(of[1])) + ")";
            }
            if (extOwner == "System.Linq.Enumerable" && EmitQuery(inv, sym, ema.Expression, args) is string query) return query;
            if (_userTypes.Contains(sym.ContainingType))
            {
                var allArgs = new List<string> { recv };
                allArgs.AddRange(args);
                return SafeId(sym.ContainingType.Name) + "." + MethodName(sym) + "(" + string.Join(", ", allArgs) + ")";
            }
        }

        if (sym.ReducedFrom != null && inv.Expression is MemberBindingExpressionSyntax) return Refuse(inv, "extension method after ?. " + inv);
        var owner = sym.ContainingType?.ToDisplayString() ?? "";
        var mn = sym.Name;

        // Numbers are written for the invariant culture anyway.
        if (mn == "ToString" && args.Count > 0 && _model.GetSymbolInfo(inv.ArgumentList.Arguments.Last().Expression).Symbol is IPropertySymbol culture && culture.Name == "InvariantCulture") args.RemoveAt(args.Count - 1);

        if (sym.MethodKind == MethodKind.LocalFunction) return MethodName(sym) + "(" + string.Join(", ", args) + ")";
        if (sym.MethodKind == MethodKind.DelegateInvoke)
        {
            var on = inv.Expression is MemberBindingExpressionSyntax ? _caVar : inv.Expression is MemberAccessExpressionSyntax dma && dma.Name.Identifier.Text == "Invoke" ? EmitExpr(dma.Expression) : EmitExpr(inv.Expression);
            var type = JavaType(sym.ContainingType);
            var run = type == "Runnable" ? "run" : type.StartsWith("Supplier<") ? "get" : type.StartsWith("Consumer<") || type.StartsWith("BiConsumer<") ? "accept" : type.StartsWith("Predicate<") ? "test"
                : type.StartsWith("Comparator<") ? "compare" : type.StartsWith("CsRuntime.CsFunc") || type.StartsWith("CsRuntime.CsAction") || IsNamedDelegate(sym.ContainingType) ? "invoke"
                : type.StartsWith("Function<") || type.StartsWith("BiFunction<") ? "apply" : null;
            if (run != null)
            {
                for (var i = 0; i < args.Count; i++) args[i] = EmitExprForType(inv.ArgumentList.Arguments[i].Expression, sym.Parameters[i].Type);
                return on + "." + run + "(" + string.Join(", ", args) + ")";
            }
        }
        if (owner == "System.Threading.Thread" && mn == "Sleep" && sym.Parameters[0].Type.SpecialType == SpecialType.System_Int32) return "CsRuntime.sleep(" + args[0] + ")";
        if (mn == "GetEnumerator" && args.Count == 0 && IsEnumerator(sym.ReturnType) && !_userTypes.Contains(sym.ContainingType) && inv.Expression is MemberAccessExpressionSyntax start)
            return "CsRuntime.enumerator(" + Sequence(start.Expression) + ")";
        if ((mn == "MoveNext" || mn == "Dispose") && args.Count == 0 && inv.Expression is MemberAccessExpressionSyntax moved && _model.GetTypeInfo(moved.Expression).Type is ITypeSymbol walker && IsEnumerator(walker))
            return EmitExpr(moved.Expression) + "." + mn + "()";
        // User method call
        if (sym.ContainingType != null && _userTypes.Contains(sym.ContainingType))
        {
            if (inv.Expression is MemberAccessExpressionSyntax uma)
                return (sym.IsStatic ? SafeId(sym.ContainingType.Name) : EmitExpr(uma.Expression)) + "." + MethodName(sym) + "(" + string.Join(", ", args) + ")";
            if (inv.Expression is MemberBindingExpressionSyntax)
                return _caVar + "." + MethodName(sym) + "(" + string.Join(", ", args) + ")";
            return MethodName(sym) + "(" + string.Join(", ", args) + ")";
        }

        string recvExpr = inv.Expression is MemberAccessExpressionSyntax rma && !(rma.Expression is PredefinedTypeSyntax) ? EmitExpr(rma.Expression)
            : inv.Expression is MemberBindingExpressionSyntax ? _caVar
            : null;

        if (owner == "System.Console")
        {
            if (sym.Parameters.Length == 1 && Kind(sym.Parameters[0].Type) == SpecialType.System_UInt64) args[0] = "CsRuntime.unsigned(" + args[0] + ")";
            if (mn == "WriteLine") return "CsRuntime.CsConsole.writeLine(" + string.Join(", ", args) + ")";
            if (mn == "Write") return "CsRuntime.CsConsole.write(" + string.Join(", ", args) + ")";
        }
        if (owner == "System.Math")
        {
            var lower = char.ToLowerInvariant(mn[0]) + mn.Substring(1);
            if (new[] { "abs", "round", "floor", "ceiling", "truncate", "sqrt", "pow", "min", "max", "clamp", "sign",
                "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh", "log", "log10", "exp", "bigMul" }.Contains(lower))
                if (args.Count > 0 && Kind(sym.Parameters[0].Type) == SpecialType.System_UInt64)
                {
                    if (lower == "min" || lower == "max") return "CsRuntime.CsMath." + lower + "Unsigned(" + string.Join(", ", args) + ")";
                    return Refuse(inv, "call with ulong " + inv);
                }
                return "CsRuntime.CsMath." + lower + "(" + string.Join(", ", args) + ")";
        }
        if (owner == "string" && sym.Parameters.Length > 0 && sym.Parameters[sym.Parameters.Length - 1].Type.ToDisplayString() == "System.StringComparison" && args.Count == sym.Parameters.Length)
        {
            var kind = _model.GetConstantValue(inv.ArgumentList.Arguments[args.Count - 1].Expression);
            var ordinal = kind.HasValue ? Convert.ToInt32(kind.Value) : -1;   // 4 is Ordinal, 5 OrdinalIgnoreCase
            var helper = new Dictionary<string, string> { ["Compare"] = "strCompare", ["Equals"] = "strEquals", ["StartsWith"] = "strStartsWith", ["EndsWith"] = "strEndsWith", ["Contains"] = "strContains", ["IndexOf"] = "strIndexOf" };
            if (ordinal >= 4 && helper.ContainsKey(mn) && (mn == "Compare" || args.Count <= (recvExpr == null || mn == "IndexOf" ? 3 : 2)) && (mn != "Compare" || args.Count == 3)
                && sym.Parameters[0].Type.SpecialType == SpecialType.System_String)
                return "CsRuntime." + helper[mn] + "(" + string.Join(", ", (sym.IsStatic ? new string[0] : new[] { recvExpr }).Concat(args.Take(args.Count - 1))) + ", " + (ordinal == 5 ? "true" : "false") + ")";
            _errors.Add(inv.GetLocation() + ": unsupported StringComparison in string." + mn + "; Ordinal and OrdinalIgnoreCase are supported");
            return "null";
        }
        if (owner == "string")
        {
            switch (mn)
            {
                case "Substring": return "CsRuntime.strSubstring(" + recvExpr + ", " + string.Join(", ", args) + ")";
                case "ToUpper": case "ToUpperInvariant": return "CsRuntime.strToUpperInvariant(" + recvExpr + ")";
                case "ToLower": case "ToLowerInvariant": return "CsRuntime.strToLowerInvariant(" + recvExpr + ")";
                case "Trim": return "CsRuntime.strTrim(" + recvExpr + (args.Count > 0 ? ", " + string.Join(", ", args) : "") + ")";
                case "TrimStart": return "CsRuntime.strTrimStart(" + recvExpr + (args.Count > 0 ? ", " + string.Join(", ", args) : "") + ")";
                case "TrimEnd": return "CsRuntime.strTrimEnd(" + recvExpr + (args.Count > 0 ? ", " + string.Join(", ", args) : "") + ")";
                case "PadLeft": return "CsRuntime.strPadLeft(" + recvExpr + ", " + string.Join(", ", args) + ")";
                case "PadRight": return "CsRuntime.strPadRight(" + recvExpr + ", " + string.Join(", ", args) + ")";
                case "CompareOrdinal" when args.Count == 2: return "CsRuntime.strCompare(" + string.Join(", ", args) + ")";
                case "Compare" when args.Count == 2 || args.Count == 3 && sym.Parameters[2].Type.SpecialType == SpecialType.System_Boolean:
                    return "CsRuntime.strCompareCulture(" + string.Join(", ", args) + ")";
                case "CompareTo" when sym.Parameters[0].Type.SpecialType == SpecialType.System_String: return "CsRuntime.strCompareCulture(" + recvExpr + ", " + args[0] + ")";
                case "Remove": return "CsRuntime.strRemove(" + recvExpr + ", " + string.Join(", ", args) + ")";
                case "Insert": return "CsRuntime.strInsert(" + recvExpr + ", " + string.Join(", ", args) + ")";
                case "Contains": return sym.Parameters[0].Type.SpecialType == SpecialType.System_Char ? "(" + recvExpr + ".indexOf(" + args[0] + ") >= 0)" : recvExpr + ".contains(" + args[0] + ")";
                case "StartsWith" when args.Count == 1 && sym.Parameters[0].Type.SpecialType == SpecialType.System_String: return recvExpr + ".startsWith(" + args[0] + ")";
                case "EndsWith" when args.Count == 1 && sym.Parameters[0].Type.SpecialType == SpecialType.System_String: return recvExpr + ".endsWith(" + args[0] + ")";
                case "StartsWith" when args.Count == 1: return "CsRuntime.strStartsWith(" + recvExpr + ", " + args[0] + ")";
                case "EndsWith" when args.Count == 1: return "CsRuntime.strEndsWith(" + recvExpr + ", " + args[0] + ")";
                case "IndexOf" when args.Count <= 2: return recvExpr + ".indexOf(" + string.Join(", ", args) + ")";
                case "LastIndexOf" when args.Count == 1: return recvExpr + ".lastIndexOf(" + string.Join(", ", args) + ")";
                case "Replace" when args.Count == 2:
                    return sym.Parameters[0].Type.SpecialType == SpecialType.System_Char
                        ? recvExpr + ".replace(" + args[0] + ", " + args[1] + ")" : "CsRuntime.strReplace(" + recvExpr + ", " + args[0] + ", " + args[1] + ")";
                case "Split": return EmitSplit(inv, sym, recvExpr, args);
                case "Concat" when args.Count > 1: return "(" + string.Join(" + ", args.Select(x => "CsRuntime.str(" + x + ")")) + ")";
                case "Join" when sym.Parameters.Length == 2 && args.Count == 2 && Kind((_model.GetTypeInfo(inv.ArgumentList.Arguments[1].Expression).Type as IArrayTypeSymbol)?.ElementType) == SpecialType.System_UInt64:
                    _errors.Add(inv.GetLocation() + ": unsupported string.Join of ulong values");
                    return "null";
                case "Join" when args.Count != 2 || sym.Parameters.Length == 2 && sym.Parameters[1].IsParams && !(_model.GetTypeInfo(inv.ArgumentList.Arguments[1].Expression).Type is IArrayTypeSymbol):
                    if (sym.Parameters.Length != 2 || !sym.Parameters[1].IsParams) break;
                    return "CsRuntime.strJoin(" + args[0] + ", new Object[] { " + string.Join(", ", args.Skip(1)) + " })";
                case "Join": return "CsRuntime.strJoin(" + string.Join(", ", args) + ")";
                case "Format": return "CsRuntime.format(" + string.Join(", ", args) + ")";
                case "IsNullOrEmpty": return "CsRuntime.strIsNullOrEmpty(" + args[0] + ")";
                case "IsNullOrWhiteSpace": return "CsRuntime.strIsNullOrWhiteSpace(" + args[0] + ")";
                case "ToCharArray": return recvExpr + ".toCharArray()";
                case "Equals": return recvExpr == null ? "Objects.equals(" + string.Join(", ", args) + ")" : "Objects.equals(" + recvExpr + ", " + args[0] + ")";
            }
        }
        if (owner == "System.Enum")
        {
            if (mn == "Parse") return "CsRuntime.CsEnum.parse(" + string.Join(", ", args) + ")";
            if (mn == "IsDefined") return "CsRuntime.CsEnum.isDefined(" + string.Join(", ", args) + ")";
            if (mn == "GetValues" && args.Count == 0 && sym.TypeArguments.Length == 1 && _userTypes.Contains(sym.TypeArguments[0])) return "CsRuntime.CsEnum.values(" + JavaType(sym.TypeArguments[0]) + ".class)";
            if (mn == "GetNames") return "CsRuntime.CsEnum.getNames(" + args[0] + ")";
        }
        if (owner == "System.Text.StringBuilder")
        {
            if (mn == "Append" && args.Count == 1) return recvExpr + ".append(" + AppendText(sym.Parameters[0].Type, args[0]) + ")";
            if (mn == "Append" && args.Count == 2 && sym.Parameters[0].Type.SpecialType == SpecialType.System_Char) return recvExpr + ".append(String.valueOf(" + args[0] + ").repeat(" + args[1] + "))";
            if (mn == "Append" && args.Count == 3 && sym.Parameters[0].Type.SpecialType == SpecialType.System_String) return recvExpr + ".append(CsRuntime.strSubstring(" + string.Join(", ", args) + "))";
            if (mn == "AppendLine" && args.Count <= 1) return recvExpr + (args.Count > 0 ? ".append(CsRuntime.str(" + args[0] + "))" : "") + ".append(\"\\n\")";
            if (mn == "ToString" && args.Count == 0) return recvExpr + ".toString()";
            if (mn == "Clear") return "CsRuntime.sbLength(" + recvExpr + ", 0)";
            if (mn == "Insert" && args.Count == 2) return "CsRuntime.sbInsert(" + recvExpr + ", " + args[0] + ", " + AppendText(sym.Parameters[1].Type, args[1]) + ")";
            if (mn == "Remove") return "CsRuntime.sbRemove(" + recvExpr + ", " + args[0] + ", " + args[1] + ")";
            if (mn == "Replace" && args.Count == 2) return "CsRuntime.sbReplace(" + recvExpr + ", String.valueOf(" + args[0] + "), String.valueOf(" + args[1] + "))";
        }
        if (owner == "char")
        {
            switch (mn)
            {
                case "IsDigit": return "Character.isDigit(" + args[0] + ")";
                case "IsLetter": return "Character.isLetter(" + args[0] + ")";
                case "IsLetterOrDigit": return "Character.isLetterOrDigit(" + args[0] + ")";
                case "IsWhiteSpace": return "CsRuntime.isWhiteSpace(" + args[0] + ")";
                case "IsUpper": return "Character.isUpperCase(" + args[0] + ")";
                case "IsLower": return "Character.isLowerCase(" + args[0] + ")";
                case "ToUpper": return "Character.toUpperCase(" + args[0] + ")";
                case "ToLower": return "Character.toLowerCase(" + args[0] + ")";
            }
        }
        if (owner == "int" && mn == "Parse") return "CsRuntime.parseInt(" + args[0] + ")";
        if (owner == "int" && mn == "TryParse") return "CsRuntime.tryParseInt(" + args[0] + ", " + args[1] + ")";
        if (owner == "int" && mn == "ToString" && args.Count == 1 && recvExpr != null) return "CsRuntime.formatInt(" + recvExpr + ", " + args[0] + ")";
        if (owner == "long" && mn == "Parse") return "CsRuntime.parseLong(" + args[0] + ")";
        if (owner == "long" && mn == "TryParse") return "CsRuntime.tryParseLong(" + args[0] + ", " + args[1] + ")";
        if (owner == "long" && mn == "ToString" && args.Count == 1 && recvExpr != null) return "CsRuntime.formatLong(" + recvExpr + ", " + args[0] + ")";
        if (owner == "double" && mn == "Parse") return "CsRuntime.parseDouble(" + args[0] + ")";
        if (owner == "double" && mn == "TryParse") return "CsRuntime.tryParseDouble(" + args[0] + ", " + args[1] + ")";
        if (owner == "double" && mn == "IsNaN") return "Double.isNaN(" + args[0] + ")";
        if (owner == "double" && mn == "IsInfinity") return "Double.isInfinite(" + args[0] + ")";
        if (owner == "double" && mn == "IsPositiveInfinity") return "(Double.isInfinite(" + args[0] + ") && (" + args[0] + ") > 0)";
        if (owner == "double" && mn == "IsNegativeInfinity") return "(Double.isInfinite(" + args[0] + ") && (" + args[0] + ") < 0)";
        if (owner == "double" && mn == "IsFinite") return "Double.isFinite(" + args[0] + ")";
        if (owner == "float" && mn == "IsNaN") return "Float.isNaN(" + args[0] + ")";
        if (owner == "float" && mn == "IsInfinity") return "Float.isInfinite(" + args[0] + ")";
        if (owner == "float" && mn == "IsPositiveInfinity") return "(Float.isInfinite(" + args[0] + ") && (" + args[0] + ") > 0)";
        if (owner == "float" && mn == "IsNegativeInfinity") return "(Float.isInfinite(" + args[0] + ") && (" + args[0] + ") < 0)";
        if (owner == "float" && mn == "IsFinite") return "Float.isFinite(" + args[0] + ")";
        if (owner == "bool" && mn == "TryParse") return "CsRuntime.tryParseBool(" + args[0] + ", " + args[1] + ")";
        if (owner == "decimal" && sym.IsStatic && new[] { "Add", "Subtract", "Multiply", "Divide", "Remainder" }.Contains(mn))
            return "CsRuntime.CsDecimal." + new Dictionary<string, string> { ["Add"] = "add", ["Subtract"] = "sub", ["Multiply"] = "mul", ["Divide"] = "div", ["Remainder"] = "rem" }[mn] + "(" + EmitExprForType(inv.ArgumentList.Arguments[0].Expression, sym.Parameters[0].Type) + ", " + EmitExprForType(inv.ArgumentList.Arguments[1].Expression, sym.Parameters[1].Type) + ")";
        if (owner == "decimal" && mn == "Parse") return "CsRuntime.CsDecimal.parse(" + args[0] + ")";
        if (mn == "ToString" && args.Count == 0 && owner == "ulong") return "Long.toUnsignedString(" + recvExpr + ")";
        if (mn == "ToString" && args.Count == 1 && recvExpr != null && Kind(sym.Parameters[0].Type) == SpecialType.System_String && (IsNumericSpecial(Kind(sym.ContainingType)) || owner == "decimal"))
            return "CsRuntime.format(\"{0:\" + " + args[0] + " + \"}\", " + (owner == "ulong" ? "CsRuntime.unsigned(" + recvExpr + ")" : recvExpr) + ")";
        if (mn == "ToString" && args.Count == 0 && recvExpr != null) return "CsRuntime.str(" + recvExpr + ")";
        if (mn == "Equals" && args.Count == 1 && recvExpr != null) return "Objects.equals(" + recvExpr + ", " + args[0] + ")";
        if (owner == "System.Linq.Enumerable" && mn == "Range") return "CsRuntime.CsLinq.range(" + string.Join(", ", args) + ")";
        if (owner == "System.Linq.Enumerable" && mn == "Repeat") return "CsRuntime.CsLinq.repeat(" + string.Join(", ", args) + ")";
        if (owner == "System.Text.RegularExpressions.Regex")
        {
            var rm = char.ToLowerInvariant(mn[0]) + mn.Substring(1);
            if (new[] { "isMatch", "match", "matches", "replace", "split" }.Contains(rm))
                return "CsRuntime.CsRegex." + rm + "(" + string.Join(", ", args) + ")";
        }
        if (owner == "System.Convert")
        {
            var cm = char.ToLowerInvariant(mn[0]) + mn.Substring(1);
            if (new[] { "toBase64String", "fromBase64String", "toInt32", "toInt64", "toDouble", "toBoolean", "toString" }.Contains(cm))
                return "CsRuntime.CsConvert." + cm + "(" + string.Join(", ", args) + ")";
        }
        if (owner == "System.Text.Encoding" && (mn == "GetBytes" || mn == "GetString"))
            return recvExpr + "." + (mn == "GetBytes" ? "getBytes" : "getString") + "(" + string.Join(", ", args) + ")";
        if (owner == "System.BitConverter")
        {
            var bm = char.ToLowerInvariant(mn[0]) + mn.Substring(1);
            if (new[] { "getBytes", "toInt32", "toInt64", "toString" }.Contains(bm))
                return "CsRuntime.CsBitConverter." + bm + "(" + string.Join(", ", args) + ")";
        }
        if (owner == "System.DateTime")
        {
            if (mn == "Parse") return "CsRuntime.CsDateTime.parse(" + args[0] + ")";
            if (mn == "IsLeapYear") return "CsRuntime.CsDateTime.isLeapYear(" + args[0] + ")";
            if (mn == "DaysInMonth") return "CsRuntime.CsDateTime.daysInMonth(" + args[0] + ", " + args[1] + ")";
            if (mn == "Compare") return "CsRuntime.CsDateTime.compare(" + args[0] + ", " + args[1] + ")";
            var dm = char.ToLowerInvariant(mn[0]) + mn.Substring(1);
            if (new[] { "addDays", "addHours", "addMinutes", "addSeconds", "add", "subtract" }.Contains(dm))
                return recvExpr + "." + dm + "(" + string.Join(", ", args) + ")";
            if (mn == "ToString" && args.Count == 1) return recvExpr + ".toString(" + args[0] + ")";
        }
        if (owner == "System.TimeSpan")
        {
            var tm = char.ToLowerInvariant(mn[0]) + mn.Substring(1);
            if (sym.IsStatic && new[] { "fromSeconds", "fromMilliseconds", "fromMinutes", "fromHours", "fromDays" }.Contains(tm))
                return "CsRuntime.CsTimeSpan." + tm + "(" + string.Join(", ", args) + ")";
            if (!sym.IsStatic && (tm == "add" || tm == "subtract"))
                return recvExpr + "." + tm + "(" + string.Join(", ", args) + ")";
        }
        if (owner == "System.Guid")
        {
            if (mn == "Parse") return "CsRuntime.CsGuid.parse(" + args[0] + ")";
            if (mn == "NewGuid") return "CsRuntime.CsGuid.newGuid()";
        }
        if (owner == "System.IO.Path")
        {
            var pm = char.ToLowerInvariant(mn[0]) + mn.Substring(1);
            if (new[] { "combine", "getFileName", "getFileNameWithoutExtension", "getExtension", "getDirectoryName", "hasExtension" }.Contains(pm))
                return "CsRuntime.CsPath." + pm + "(" + string.Join(", ", args) + ")";
        }
        if (owner == "System.Numerics.BigInteger")
        {
            if (mn == "Parse") return "CsRuntime.CsBigInt.parse(" + args[0] + ")";
            if (mn == "Pow") return "CsRuntime.CsBigInt.pow(" + string.Join(", ", args) + ")";
            if (mn == "Abs") return "CsRuntime.CsBigInt.abs(" + args[0] + ")";
            if (mn == "GreatestCommonDivisor") return "CsRuntime.CsBigInt.gcd(" + string.Join(", ", args) + ")";
        }
        if (owner.StartsWith("System.Collections.Generic.List<") || owner.StartsWith("System.Collections.Generic.IList<"))
        {
            var elemTy = sym.ContainingType.TypeArguments.Length > 0 ? sym.ContainingType.TypeArguments[0] : null;
            var argExprs = inv.ArgumentList.Arguments;
            if (mn == "Add") return recvExpr + ".add(" + EmitExprForType(argExprs[0].Expression, elemTy) + ")";
            if (mn == "AddRange") return "CsRuntime.listAddRange(" + recvExpr + ", " + Sequence(argExprs[0].Expression) + ")";
            if (mn == "ToArray") return ToArray(recvExpr, elemTy);
            if (mn == "Exists") return "CsRuntime.CsLinq.any(" + recvExpr + ", " + args[0] + ")";
            if (mn == "TrueForAll") return "CsRuntime.CsLinq.all(" + recvExpr + ", " + args[0] + ")";
            if (mn == "FindAll") return "CsRuntime.CsLinq.toList(CsRuntime.CsLinq.where(" + recvExpr + ", " + args[0] + "))";
            if (mn == "Find") return "CsRuntime.CsLinq.firstOrDefault(CsRuntime.CsLinq.where(" + recvExpr + ", " + args[0] + "), " + BoxedDefault(elemTy) + ")";
            if (mn == "FindIndex" && args.Count == 1) return "CsRuntime.listFindIndex(" + recvExpr + ", " + args[0] + ")";
            if (mn == "RemoveAll") return "CsRuntime.listRemoveAll(" + recvExpr + ", " + args[0] + ")";
            if (mn == "GetRange") return "CsRuntime.listGetRange(" + recvExpr + ", " + args[0] + ", " + args[1] + ")";
            if (mn == "ForEach") return recvExpr + ".forEach(" + args[0] + ")";
            if (mn == "Insert") return recvExpr + ".add(" + args[0] + ", " + EmitExprForType(argExprs[1].Expression, elemTy) + ")";
            if (mn == "IndexOf") return recvExpr + ".indexOf(" + EmitExprForType(argExprs[0].Expression, elemTy) + ")";
            if (mn == "Remove") return recvExpr + ".remove((Object)(" + EmitExprForType(argExprs[0].Expression, elemTy) + "))";
            if (mn == "RemoveAt") return "CsRuntime.listRemoveAt(" + recvExpr + ", " + args[0] + ")";
            if (mn == "Contains") return recvExpr + ".contains(" + EmitExprForType(argExprs[0].Expression, elemTy) + ")";
            if (mn == "Clear") return recvExpr + ".clear()";
            if (mn == "Sort" && args.Count == 0) return recvExpr + ".sort(CsRuntime.defaultOrder())";
            if (mn == "Sort" && args.Count == 1 && sym.Parameters[0].Type.TypeKind == TypeKind.Delegate) return recvExpr + ".sort(" + args[0] + ")";
            if (mn == "Reverse") return "Collections.reverse(" + recvExpr + ")";
        }
        if (owner.StartsWith("System.Collections.Generic.Dictionary<") || owner.StartsWith("System.Collections.Generic.SortedDictionary<") || owner.StartsWith("System.Collections.Generic.IDictionary<") || owner.StartsWith("System.Collections.Generic.IReadOnlyDictionary<"))
        {
            var keyTy = sym.ContainingType.TypeArguments.Length > 0 ? sym.ContainingType.TypeArguments[0] : null;
            var valTy = sym.ContainingType.TypeArguments.Length > 1 ? sym.ContainingType.TypeArguments[1] : null;
            var argExprs = inv.ArgumentList.Arguments;
            if (mn == "Add") return "CsRuntime.dictAdd(" + recvExpr + ", " + EmitExprForType(argExprs[0].Expression, keyTy) + ", " + EmitExprForType(argExprs[1].Expression, valTy) + ")";
            if (mn == "TryGetValue") return "CsRuntime.dictTryGetValue(" + recvExpr + ", " + EmitExprForType(argExprs[0].Expression, keyTy) + ", " + args[1] + ")";
            if (mn == "ContainsKey") return recvExpr + ".containsKey(" + EmitExprForType(argExprs[0].Expression, keyTy) + ")";
            if (mn == "Remove") return "CsRuntime.dictRemove(" + recvExpr + ", " + EmitExprForType(argExprs[0].Expression, keyTy) + (args.Count > 1 ? ", " + args[1] : "") + ")";
            if (mn == "ContainsValue") return recvExpr + ".containsValue(" + EmitExprForType(argExprs[0].Expression, valTy) + ")";
            if (mn == "TryAdd") return "CsRuntime.dictTryAdd(" + recvExpr + ", " + EmitExprForType(argExprs[0].Expression, keyTy) + ", " + EmitExprForType(argExprs[1].Expression, valTy) + ")";
            if (mn == "Clear") return recvExpr + ".clear()";
        }
        if (owner.StartsWith("System.Collections.Generic.HashSet<"))
        {
            if (mn == "Add") return recvExpr + ".add(" + args[0] + ")";
            if (mn == "Contains") return recvExpr + ".contains(" + args[0] + ")";
            if (mn == "Remove") return recvExpr + ".remove(" + args[0] + ")";
            if (mn == "Clear") return recvExpr + ".clear()";
            if (mn == "UnionWith" || mn == "IntersectWith" || mn == "ExceptWith") args[0] = Sequence(inv.ArgumentList.Arguments[0].Expression);
            if (mn == "SetEquals" || mn == "IsSubsetOf" || mn == "IsSupersetOf" || mn == "Overlaps") return "CsRuntime.set" + mn.Replace("Set", "") + "(" + recvExpr + ", " + Sequence(inv.ArgumentList.Arguments[0].Expression) + ")";
            if (mn == "UnionWith") return "CsRuntime.setUnionWith(" + recvExpr + ", " + args[0] + ")";
            if (mn == "IntersectWith") return "CsRuntime.setIntersectWith(" + recvExpr + ", " + args[0] + ")";
            if (mn == "ExceptWith") return "CsRuntime.setExceptWith(" + recvExpr + ", " + args[0] + ")";
        }
        if (owner.StartsWith("System.Collections.Generic.Queue<"))
        {
            if (mn == "Enqueue") return recvExpr + ".addLast(" + args[0] + ")";
            if (mn == "Dequeue" || mn == "Peek") return "CsRuntime.first(" + recvExpr + ", \"Queue\", " + (mn == "Peek" ? "false" : "true") + ")";
            if (mn == "Clear") return recvExpr + ".clear()";
        }
        if (owner.StartsWith("System.Collections.Generic.Stack<"))
        {
            if (mn == "Push") return recvExpr + ".push(" + args[0] + ")";
            if (mn == "Pop" || mn == "Peek") return "CsRuntime.first(" + recvExpr + ", \"Stack\", " + (mn == "Peek" ? "false" : "true") + ")";
            if (mn == "Clear") return recvExpr + ".clear()";
        }
        if (mn == "GetValueOrDefault" && IsLifted(sym.ContainingType) && inv.Expression is MemberAccessExpressionSyntax maybe)
        {
            var kept = Once(maybe.Expression);
            if (args.Count > 0 && !IsRepeatable(inv.ArgumentList.Arguments[0].Expression) && !_model.GetConstantValue(inv.ArgumentList.Arguments[0].Expression).HasValue) return Refuse(inv, "call " + inv);
            return "(" + kept.Item1 + " != null ? " + kept.Item2 + " : " + (args.Count > 0 ? EmitExprForType(inv.ArgumentList.Arguments[0].Expression, sym.ContainingType.TypeArguments[0]) : BoxedDefault(sym.ContainingType.TypeArguments[0])) + ")";
        }
        if (mn == "GetLength" && args.Count == 1 && owner == "System.Array") return "CsRuntime.dimension(" + recvExpr + ", " + args[0] + ")";
        if (mn == "CompareTo" && args.Count == 1 && recvExpr != null && (IsNumericSpecial(Kind(sym.ContainingType)) || sym.ContainingType.ToDisplayString().StartsWith("System.IComparable<")))
            return "CsRuntime.<" + JavaType(_model.GetTypeInfo(((MemberAccessExpressionSyntax)inv.Expression).Expression).Type, true) + ">defaultOrder().compare(" + recvExpr + ", " + args[0] + ")";
        if (inv.Expression is MemberAccessExpressionSyntax up && up.Expression is BaseExpressionSyntax && (mn == "ToString" || mn == "Equals" || mn == "GetHashCode")) _errors.Add(inv.GetLocation() + ": unsupported call of the " + mn + " of object");
        if (mn == "GetHashCode" && recvExpr != null && args.Count == 0 && _model.GetTypeInfo(((inv.Expression as MemberAccessExpressionSyntax)?.Expression) ?? inv).Type is ITypeSymbol hashed && (Kind(hashed) == SpecialType.System_Int32 || _userTypes.Contains(hashed)))
            return "Objects.hashCode(" + recvExpr + ")";
        if (owner == "System.Array")
        {
            if (mn == "Sort" && args.Count == 1)
            {
                var sorted = (_model.GetTypeInfo(inv.ArgumentList.Arguments[0].Expression).Type as IArrayTypeSymbol)?.ElementType;
                return "Arrays.sort(" + args[0] + (sorted != null && sorted.IsValueType && sorted.SpecialType != SpecialType.None && sorted.SpecialType != SpecialType.System_Decimal ? "" : ", CsRuntime.defaultOrder()") + ")";
            }
            if (mn == "Clone" && _model.GetTypeInfo(((MemberAccessExpressionSyntax)inv.Expression).Expression).Type is IArrayTypeSymbol flat && flat.Rank == 1 && !IsCopied(flat.ElementType)) return recvExpr + ".clone()";
            if (mn == "Reverse" && args.Count == 1) return "CsRuntime.arrayReverse(" + args[0] + ")";
            if (mn == "Fill" && args.Count == 2 && sym.TypeArguments.Length == 1 && !IsCopied(sym.TypeArguments[0])) return "Arrays.fill(" + args[0] + ", " + (JavaType(_model.GetTypeInfo(inv.ArgumentList.Arguments[0].Expression).Type) == "byte[]" ? "(byte)(" + args[1] + ")" : EmitExprForType(inv.ArgumentList.Arguments[1].Expression, sym.TypeArguments[0])) + ")";
            if (mn == "IndexOf" && (_model.GetTypeInfo(inv.ArgumentList.Arguments[0].Expression).Type as IArrayTypeSymbol)?.ElementType.SpecialType != SpecialType.System_Byte) return "CsRuntime.CsLinq.of(" + args[0] + ").indexOf(" + args[1] + ")";
            if (mn == "IndexOf") return "Arrays.asList(" + args[0] + ").indexOf(" + args[1] + ")";
        }

        switch (owner + "#" + mn + "(" + args.Count + ")")
        {
            // an array of structs that Java holds as objects would share them after a copy
            case "System.Array#Copy(3)" when CopiesPlainly(inv, 1): return "CsRuntime.arrayCopy(" + args[0] + ", 0, " + args[1] + ", 0, " + args[2] + ")";
            case "System.Array#Copy(5)" when CopiesPlainly(inv, 2): return "CsRuntime.arrayCopy(" + string.Join(", ", args) + ")";
            case "System.Array#Clear(1)" when CopiesPlainly(inv, 0): return "CsRuntime.arrayClear(" + args[0] + ", 0, " + args[0] + ".length)";
            case "System.Array#Clear(3)" when CopiesPlainly(inv, 0): return "CsRuntime.arrayClear(" + string.Join(", ", args) + ")";
            case "string#CompareOrdinal(5)": return "CsRuntime.strCompareAt(" + string.Join(", ", args) + ")";
            case "string#IndexOfAny(1)": return "CsRuntime.strIndexOfAny(" + recvExpr + ", " + args[0] + ")";
            case "char#ToLowerInvariant(1)": return "Character.toLowerCase(" + args[0] + ")";
            case "char#ToUpperInvariant(1)": return "Character.toUpperCase(" + args[0] + ")";
            case "ulong#Parse(1)" when Kind(sym.Parameters[0].Type) == SpecialType.System_String: return "CsRuntime.parseUnsigned(" + args[0] + ", 64)";
            case "uint#Parse(1)" when Kind(sym.Parameters[0].Type) == SpecialType.System_String: return "CsRuntime.parseUnsigned(" + args[0] + ", 32)";
            case "System.Text.StringBuilder#ToString(2)": return "CsRuntime.strSubstring(" + recvExpr + ".toString(), " + args[0] + ", " + args[1] + ")";
            case "System.BitConverter#DoubleToInt64Bits(1)": return "Double.doubleToRawLongBits(" + args[0] + ")";
            case "System.BitConverter#Int64BitsToDouble(1)": return "Double.longBitsToDouble(" + args[0] + ")";
            case "System.Environment#Exit(1)": return "CsRuntime.exit(" + args[0] + ")";
        }
        if (owner == "System.IO.TextWriter" && (mn == "Write" || mn == "WriteLine") && args.Count == 1 && inv.Expression is MemberAccessExpressionSyntax to && to.Expression.ToString() is "Console.Error" or "System.Console.Error")
            return "System.err.print" + (mn == "Write" ? "" : "ln") + "(CsRuntime.str(" + args[0] + "))";
        if (owner == "System.IO.TextReader" && mn == "ReadToEnd" && inv.Expression is MemberAccessExpressionSyntax from && from.Expression.ToString() is "Console.In" or "System.Console.In") return "CsRuntime.readAll()";
        if (mn == "RemoveRange" && args.Count == 2 && sym.ContainingType.OriginalDefinition.ToDisplayString() == "System.Collections.Generic.List<T>") return "CsRuntime.listRemoveRange(" + recvExpr + ", " + args[0] + ", " + args[1] + ")";
        var trapKey = owner + "#" + mn + "(" + args.Count + ")";
        _traps[trapKey] = "unmapped .NET BCL method";
        return "CsRuntime." + TrapType(sym.ReturnType) + "trap(" + Json(trapKey) + ")";
    }

    static bool CopiesPlainly(InvocationExpressionSyntax inv, int at) => _model.GetTypeInfo(inv.ArgumentList.Arguments[at].Expression).Type is IArrayTypeSymbol array && array.Rank == 1 && !IsCopied(array.ElementType)
        && (at == 0 || SymbolEqualityComparer.Default.Equals(array, _model.GetTypeInfo(inv.ArgumentList.Arguments[0].Expression).Type));

    static bool IsNumericSpecial(SpecialType st)
    {
        switch (st)
        {
            case SpecialType.System_SByte:
            case SpecialType.System_Byte:
            case SpecialType.System_Int16:
            case SpecialType.System_UInt16:
            case SpecialType.System_Char:
            case SpecialType.System_Int32:
            case SpecialType.System_UInt32:
            case SpecialType.System_Int64:
            case SpecialType.System_UInt64:
            case SpecialType.System_Single:
            case SpecialType.System_Double:
                return true;
            default:
                return false;
        }
    }

    static string EmitExprForType(ExpressionSyntax expr, ITypeSymbol targetType)
    {
        var emitted = EmitExpr(expr);
        var srcType = _model.GetTypeInfo(expr).Type;
        if (targetType == null) return emitted;
        if (srcType == null || SymbolEqualityComparer.Default.Equals(srcType, targetType)) return emitted;
        if (expr is LiteralExpressionSyntax lit && lit.IsKind(SyntaxKind.NullLiteralExpression)) return emitted;
        if (targetType is INamedTypeSymbol tnt && tnt.OriginalDefinition.SpecialType == SpecialType.System_Nullable_T)
            targetType = tnt.TypeArguments[0];
        if (srcType is INamedTypeSymbol snt && snt.OriginalDefinition.SpecialType == SpecialType.System_Nullable_T)
            srcType = snt.TypeArguments[0];
        if (Kind(targetType) == SpecialType.System_Decimal && IsWhole(Kind(srcType))) return "CsRuntime.CsDecimal.of(" + emitted + ")";
        if (srcType.SpecialType == targetType.SpecialType) return emitted;
        // Java never widens and boxes in one step (e.g. int -> long -> Long).
        if (IsNumericSpecial(srcType.SpecialType) && IsNumericSpecial(targetType.SpecialType))
        {
            var jPrim = JavaType(targetType, boxed: false);
            return "((" + jPrim + ")(" + emitted + "))";
        }
        return emitted;
    }

    static string TypeArgList(INamedTypeSymbol ty)
    {
        if (ty != null && ty.TypeArguments.Any(a => Kind(a) == SpecialType.System_UInt64)) _errors.Add("unsupported collection of ulong: " + ty);
        return TypeArgs(ty);
    }

    static string TypeArgs(INamedTypeSymbol ty)
        => ty != null && ty.TypeArguments.Length > 0
            ? "<" + string.Join(", ", ty.TypeArguments.Select(a => JavaType(a, boxed: true))) + ">"
            : "<>";

    static string SortedFrom(string type)
    {
        _errors.Add("unsupported constructor of " + type + " with arguments; fill the collection after creating it");
        return "null";
    }

    static string CollectionCtor(INamedTypeSymbol ty, string full, string args)
    {
        var targs = TypeArgList(ty);
        if (full == "System.Collections.Generic.List<T>") return "new CsRuntime.CsList" + targs + "(" + args + ")";
        if (full == "System.Collections.Generic.Dictionary<TKey, TValue>") return "new CsRuntime.CsDictionary" + targs + "(" + args + ")";
        if (full == "System.Collections.Generic.SortedDictionary<TKey, TValue>") return args == "" ? "new TreeMap" + targs + "(CsRuntime.defaultOrder())" : SortedFrom(full);
        if (full == "System.Collections.Generic.SortedSet<T>") return args == "" ? "new TreeSet" + targs + "(CsRuntime.defaultOrder())" : SortedFrom(full);
        if (full == "System.Collections.Generic.HashSet<T>") return "new CsRuntime.CsSet" + targs + "(" + args + ")";
        if (full == "System.Collections.Generic.Queue<T>") return "new ArrayDeque" + targs + "(" + args + ")";
        if (full == "System.Collections.Generic.Stack<T>") return "new ArrayDeque" + targs + "(" + args + ")";
        return "new " + JavaType(ty) + "(" + args + ")";
    }

    static string EmitObjectCreation(ObjectCreationExpressionSyntax oc)
    {
        var ty = (_model.GetTypeInfo(oc).Type ?? _model.GetSymbolInfo(oc.Type).Symbol as ITypeSymbol) as INamedTypeSymbol;
        if (NewTaskSource(ty, oc) is string source) return source;
        var args = oc.ArgumentList != null ? string.Join(", ", CollectionArguments(oc.ArgumentList, _model.GetSymbolInfo(oc).Symbol as IMethodSymbol, oc)) : "";
        if (_model.GetTypeInfo(oc).Type?.SpecialType == SpecialType.System_String && oc.ArgumentList?.Arguments.Count == 2)
            return "String.valueOf(" + EmitExpr(oc.ArgumentList.Arguments[0].Expression) + ").repeat(" + EmitExpr(oc.ArgumentList.Arguments[1].Expression) + ")";
        var full = ty?.ConstructedFrom.ToDisplayString() ?? "";
        var ctor = CollectionCtor(ty, full, args);

        return ApplyInitializer(ctor, ty, full, oc.Initializer);
    }

    static string ApplyInitializer(string ctor, INamedTypeSymbol ty, string full, InitializerExpressionSyntax initializer)
    {
        if (initializer == null || initializer.Expressions.Count == 0) return ctor;
        var targs = TypeArgList(ty);
        if (full == "System.Collections.Generic.List<T>")
        {
            var elemTy = ty != null && ty.TypeArguments.Length > 0 ? ty.TypeArguments[0] : null;
            var items = string.Join(", ", initializer.Expressions.Select(e => EmitExprForType(e, elemTy)));
            return "new CsRuntime.CsList" + targs + "(Arrays.asList(" + items + "))";
        }
        if (full == "System.Collections.Generic.HashSet<T>" || full == "System.Collections.Generic.SortedSet<T>")
        {
            var elemTy = ty != null && ty.TypeArguments.Length > 0 ? ty.TypeArguments[0] : null;
            var impl = full.Contains("Sorted") ? "TreeSet" : "CsRuntime.CsSet";
            var items = string.Join(", ", initializer.Expressions.Select(e => EmitExprForType(e, elemTy)));
            if (impl == "TreeSet") return "((Supplier<" + JavaType(ty) + ">)(() -> { var _s" + (++_tmp) + " = new TreeSet" + targs + "(CsRuntime.defaultOrder()); _s" + _tmp + ".addAll(Arrays.asList(" + items + ")); return _s" + _tmp + "; })).get()";
            return "new " + impl + targs + "(Arrays.asList(" + items + "))";
        }
        if (full == "System.Collections.Generic.Dictionary<TKey, TValue>" || full == "System.Collections.Generic.SortedDictionary<TKey, TValue>")
        {
            var mv = "_m" + (++_tmp);
            var mType = JavaType(ty);
            var impl = full.Contains("Sorted") ? "TreeMap" : "CsRuntime.CsDictionary";
            var keyTy = ty != null && ty.TypeArguments.Length > 0 ? ty.TypeArguments[0] : null;
            var valTy = ty != null && ty.TypeArguments.Length > 1 ? ty.TypeArguments[1] : null;
            var puts = new List<string>();
            foreach (var item in initializer.Expressions)
            {
                if (item is InitializerExpressionSyntax pair && pair.Expressions.Count == 2)
                    puts.Add("CsRuntime.dictAdd(" + mv + ", " + EmitExprForType(pair.Expressions[0], keyTy) + ", " + EmitExprForType(pair.Expressions[1], valTy) + ");");
                else if (item is AssignmentExpressionSyntax kv && kv.Left is ImplicitElementAccessSyntax iea && iea.ArgumentList.Arguments.Count == 1)
                    puts.Add(mv + ".put(" + EmitExprForType(iea.ArgumentList.Arguments[0].Expression, keyTy) + ", " + EmitExprForType(kv.Right, valTy) + ");");
            }
            if (puts.Count > 0)
                return "((Supplier<" + mType + ">)(() -> { " + mType + " " + mv + " = new " + impl + targs + (impl == "TreeMap" ? "(CsRuntime.defaultOrder()); " : "(); ") + string.Join(" ", puts) + " return " + mv + "; })).get()";
        }
        if (initializer.IsKind(SyntaxKind.CollectionInitializerExpression) && ty != null && _userTypes.Contains(ty))
        {
            var into = "_c" + (++_tmp);
            var adds = initializer.Expressions.Select(e =>
            {
                var add = _model.GetCollectionInitializerSymbolInfo(e).Symbol as IMethodSymbol;
                var given = e is InitializerExpressionSyntax several ? several.Expressions.ToList() : new List<ExpressionSyntax> { e };
                if (add == null || add.IsExtensionMethod || add.Parameters.Length != given.Count || add.Parameters.Any(p => p.IsParams)) return Refuse(e, "initializer " + e);
                return into + "." + MethodName(add) + "(" + string.Join(", ", given.Select((g, i) => EmitExprForType(g, add.Parameters[i].Type))) + ");";
            }).ToList();
            return "((Supplier<" + JavaType(ty) + ">)(() -> { " + JavaType(ty) + " " + into + " = " + ctor + "; " + string.Join(" ", adds) + " return " + into + "; })).get()";
        }
        if (initializer.IsKind(SyntaxKind.ObjectInitializerExpression) && ty != null)
        {
            var ov = "_obj" + (++_tmp);
            var oType = JavaType(ty);
            var assigns = new List<string>();
            foreach (var item in initializer.Expressions)
            {
                if (item is AssignmentExpressionSyntax kv && kv.Left is IdentifierNameSyntax fid)
                {
                    var fsym = _model.GetSymbolInfo(fid).Symbol;
                    var rv = EmitExprForType(kv.Right, _model.GetTypeInfo(fid).Type);
                    if (fsym is IPropertySymbol)
                        assigns.Add(ov + ".set_" + SafeId(fid.Identifier.Text) + "(" + rv + ");");
                    else
                        assigns.Add(ov + "." + SafeId(fid.Identifier.Text) + " = " + rv + ";");
                }
                else _errors.Add(item.GetLocation() + ": unsupported initializer " + item);
            }
            if (assigns.Count > 0)
                return "((Supplier<" + oType + ">)(() -> { " + oType + " " + ov + " = " + ctor + "; " + string.Join(" ", assigns) + " return " + ov + "; })).get()";
        }
        _errors.Add(initializer.GetLocation() + ": unsupported initializer " + initializer);
        return ctor;
    }

    static string EmitImplicitObjectCreation(ImplicitObjectCreationExpressionSyntax ioc)
    {
        var ty = _model.GetTypeInfo(ioc).Type as INamedTypeSymbol;
        if (NewTaskSource(ty, ioc) is string source) return source;
        var args = ioc.ArgumentList != null ? string.Join(", ", CollectionArguments(ioc.ArgumentList, _model.GetSymbolInfo(ioc).Symbol as IMethodSymbol, ioc)) : "";
        var full = ty?.ConstructedFrom.ToDisplayString() ?? "";
        var ctor = CollectionCtor(ty, full, args);
        return ApplyInitializer(ctor, ty, full, ioc.Initializer);
    }

    static string EmitArrayCreation(ArrayCreationExpressionSyntax ac)
    {
        var type = (IArrayTypeSymbol)(_model.GetTypeInfo(ac).Type ?? _model.GetTypeInfo(ac.Type).Type);
        if (ac.Initializer != null) return EmitArrayOf(type, ac.Initializer);
        var full = JavaType(type);
        var leaf = full.Substring(0, full.IndexOf("[]", StringComparison.Ordinal) < 0 ? full.Length : full.TrimEnd('[', ']').Length);
        var sizes = ac.Type.RankSpecifiers[0].Sizes;
        var rest = string.Concat(Enumerable.Repeat("[]", (full.Length - leaf.Length) / 2 - sizes.Count));
        var raw = leaf.IndexOf('<') < 0 ? leaf : leaf.Substring(0, leaf.IndexOf('<'));
        var made = (raw == leaf ? "" : "(" + full + ") ") + "new " + raw + "[" + string.Join("][", sizes.Select(EmitExpr)) + "]" + rest;
        var element = type.ElementType;
        if (element is ITypeParameterSymbol erased)
        {
            // An array of T is an array of what T is erased to. Elements never stored are caught when they are read (``item``).
            if (sizes.Count > 1) return Refuse(ac, "array of " + element + " with several dimensions");
            var bound = TypeParameter(erased);
            var from = bound.IndexOf(" extends ", StringComparison.Ordinal);
            var of = from < 0 ? "Object" : bound.Substring(from + " extends ".Length).Split('&')[0].Split('<')[0].Trim();
            return "((" + full + ") (Object[]) new " + of + "[" + EmitExpr(sizes[0]) + "])";
        }
        if (element.IsReferenceType || IsLifted(element) || JavaType(element) != JavaType(element, true) || element is ITypeParameterSymbol) return raw == leaf ? made : "(" + made + ")";
        if (sizes.Count > 1) _errors.Add(ac.GetLocation() + ": unsupported array of " + element + " with several dimensions");
        return "CsRuntime.fill(" + made + ", () -> " + DefaultVal(element) + ")";   // no element is null
    }

    static string EmitArrayOf(ITypeSymbol type, InitializerExpressionSyntax values)
    {
        var array = (IArrayTypeSymbol)type;
        var full = JavaType(array);
        string Items(InitializerExpressionSyntax list) => string.Join(", ", list.Expressions.Select(x => x is InitializerExpressionSyntax row && array.Rank > 1 ? "{ " + Items(row) + " }"
            : full == "byte[]" ? "(byte)(" + EmitExpr(x) + ")" : EmitExprForType(x, array.ElementType)));
        var open = full.IndexOf('<');
        return open < 0 ? "new " + full + " { " + Items(values) + " }" : "((" + full + ") new " + full.Substring(0, open) + full.Substring(full.LastIndexOf('>') + 1) + " { " + Items(values) + " })";
    }

    static string EmitSwitchExpr(SwitchExpressionSyntax sx)
    {
        if (!PlainSwitch(sx)) return EmitPatternChoice(sx);
        var sel = EmitExpr(sx.GoverningExpression);
        var sb = new StringBuilder("(switch (" + sel + ") { ");
        foreach (var arm in sx.Arms)
        {
            if (arm.Pattern is DiscardPatternSyntax) sb.Append("default -> ").Append(EmitArm(arm.Expression)).Append("; ");
            else if (arm.Pattern is ConstantPatternSyntax cp) sb.Append("case ").Append(CaseLabel(cp.Expression)).Append(" -> ").Append(EmitArm(arm.Expression)).Append("; ");
        }
        return sb.Append("})").ToString();
    }

    // ---- names -----------------------------------------------------------------------------------------------------

    /// <summary>Finds a type by its definition, so that Box&lt;int&gt; is the user's Box&lt;T&gt;.</summary>
    sealed class ByDefinition : IEqualityComparer<INamedTypeSymbol>
    {
        public bool Equals(INamedTypeSymbol a, INamedTypeSymbol b) => SymbolEqualityComparer.Default.Equals(a?.OriginalDefinition, b?.OriginalDefinition);
        public int GetHashCode(INamedTypeSymbol t) => SymbolEqualityComparer.Default.GetHashCode(t.OriginalDefinition);
    }

    static readonly HashSet<string> BclExceptions = new HashSet<string>
    {
        "System.SystemException", "System.ApplicationException", "System.InvalidOperationException", "System.ArgumentException", "System.ArgumentNullException",
        "System.ArgumentOutOfRangeException", "System.Collections.Generic.KeyNotFoundException", "System.ArithmeticException", "System.OverflowException",
        "System.AggregateException", "System.OperationCanceledException", "System.Threading.Tasks.TaskCanceledException", "System.TimeoutException",
        "System.DivideByZeroException", "System.FormatException", "System.NotSupportedException", "System.NotImplementedException",
        "System.IndexOutOfRangeException", "System.NullReferenceException", "System.InvalidCastException",
    };
    static readonly HashSet<IParameterSymbol> _boxedParams = new HashSet<IParameterSymbol>(SymbolEqualityComparer.Default);
    static List<string> _hoist = new List<string>();   // variables that expressions of the current statement need
    static List<string> _lifted = new List<string>();   // local functions, which become methods
    static string _switchLabel;   // what ``break`` leaves inside a switch that became an if chain
    static string _caught;   // what ``throw;`` throws again

    static string Refuse(SyntaxNode node, string what)
    {
        _errors.Add(node.GetLocation() + ": unsupported " + what);
        return "null";
    }

    static bool IsException(ITypeSymbol t)
    {
        for (; t != null; t = t.BaseType) if (t.ToDisplayString() == "System.Exception") return true;
        return false;
    }
    static bool IsLifted(ITypeSymbol t) => t is INamedTypeSymbol n && n.OriginalDefinition.SpecialType == SpecialType.System_Nullable_T;
    static ITypeSymbol Bare(ITypeSymbol t) => IsLifted(t) ? ((INamedTypeSymbol)t).TypeArguments[0] : t;
    static bool IsOrder(INamedTypeSymbol i, INamedTypeSymbol self)
        => i.OriginalDefinition.ToDisplayString().StartsWith("System.IComparable<") && SymbolEqualityComparer.Default.Equals(i.TypeArguments[0], self);
    static bool IsNumber(ITypeSymbol t) => IsNumericSpecial(Kind(t)) && Kind(t) != SpecialType.System_UInt64;
    static string TupleType(INamedTypeSymbol t)
    {
        if (t == null || t.TupleElements.Length > 4) _errors.Add("unsupported tuple " + t + " of more than 4 values");
        return "CsRuntime.CsTuple" + (t == null ? 2 : t.TupleElements.Length);
    }
    static List<ITypeParameterSymbol> AllTypeParameters(INamedTypeSymbol t)
    {
        var all = new List<ITypeParameterSymbol>();
        if (t != null && t.TypeKind != TypeKind.Enum) for (; t != null; t = t.ContainingType) all.InsertRange(0, t.TypeParameters);
        return all;
    }
    static string TypeParameters(INamedTypeSymbol t) => AllTypeParameters(t).Count == 0 ? "" : "<" + string.Join(", ", AllTypeParameters(t).Select(p => SafeId(p.Name))) + ">";
    static string TypeParameter(ITypeParameterSymbol p)
    {
        var bounds = p.ConstraintTypes.OfType<INamedTypeSymbol>().Where(c => _userTypes.Contains(c)).OrderBy(c => c.TypeKind == TypeKind.Interface).Select(c => JavaType(c)).ToList();
        return SafeId(p.Name) + (bounds.Count > 0 ? " extends " + string.Join(" & ", bounds) : "");
    }
    static string BoxedDefault(ITypeSymbol t)
    {
        var type = JavaType(t);
        return type == "char" || type == "short" || type == "byte" ? "(" + type + ")0" : DefaultVal(t);
    }

    /// <summary><c>f(x).Field += y;</c> with the object in a local, so that Java reads and writes the field of one object.</summary>
    static CSharpCompilation Hold(CSharpCompilation comp)
    {
        foreach (var tree in comp.SyntaxTrees)
        {
            var model = comp.GetSemanticModel(tree);
            var found = tree.GetRoot().DescendantNodes().OfType<ExpressionStatementSyntax>().Where(s => Updated(s.Expression) is MemberAccessExpressionSyntax place
                && place.Expression.DescendantNodesAndSelf().Any(n => n is InvocationExpressionSyntax) && model.GetTypeInfo(place.Expression).Type is ITypeSymbol t && t.IsReferenceType && t.TypeKind != TypeKind.Dynamic
                && model.GetSymbolInfo(place).Symbol is ISymbol f && (f is IFieldSymbol || f is IPropertySymbol)).ToList();
            if (found.Count == 0) continue;
            var root = tree.GetRoot().ReplaceNodes(found, (was, now) =>
            {
                var name = "held_at" + was.SpanStart;
                var place = (MemberAccessExpressionSyntax)Updated(now.Expression);
                var local = SyntaxFactory.ParseStatement("var " + name + " = " + place.Expression.WithoutTrivia().ToFullString() + ";\n");
                return SyntaxFactory.Block(local, now.ReplaceNode(place.Expression, SyntaxFactory.IdentifierName(name))).WithTriviaFrom(was);
            });
            comp = comp.ReplaceSyntaxTree(tree, tree.WithRootAndOptions(root, tree.Options));
        }
        return comp;
    }
    static ExpressionSyntax Updated(ExpressionSyntax e) => e is AssignmentExpressionSyntax a && !a.IsKind(SyntaxKind.SimpleAssignmentExpression) ? a.Left
        : e is PostfixUnaryExpressionSyntax p && !p.IsKind(SyntaxKind.SuppressNullableWarningExpression) ? p.Operand
        : e is PrefixUnaryExpressionSyntax q && (q.IsKind(SyntaxKind.PreIncrementExpression) || q.IsKind(SyntaxKind.PreDecrementExpression)) ? q.Operand : null;

    /// <summary>The trees with other names for the lambda parameters that hide a parameter or a local around them, which Java does not
    /// allow.</summary>
    static CSharpCompilation Unshadow(CSharpCompilation comp)
    {
        var any = false;
        var result = new List<SyntaxTree>();
        foreach (var tree in comp.SyntaxTrees)
        {
            var root = tree.GetRoot();
            var model = comp.GetSemanticModel(tree);
            var names = new Dictionary<ISymbol, string>(SymbolEqualityComparer.Default);
            foreach (var inner in root.DescendantNodes().OfType<ParameterSyntax>())
            {
                var owner = inner.Ancestors().FirstOrDefault(n => n is AnonymousFunctionExpressionSyntax || n is BaseMethodDeclarationSyntax || n is LocalFunctionStatementSyntax || n is BaseTypeDeclarationSyntax);
                if (!(owner is AnonymousFunctionExpressionSyntax) || inner.Identifier.Text == "_" || !(model.GetDeclaredSymbol(inner) is IParameterSymbol own)) continue;
                if (model.LookupSymbols(owner.SpanStart, name: inner.Identifier.Text).Any(o => o is ILocalSymbol || o is IParameterSymbol))
                    names[own] = inner.Identifier.Text + "_at" + inner.SpanStart;
            }
            if (names.Count == 0) { result.Add(tree); continue; }
            any = true;
            var tokens = new Dictionary<SyntaxToken, string>();
            foreach (var node in root.DescendantNodes())
            {
                if (node is ParameterSyntax d && model.GetDeclaredSymbol(d) is ISymbol made && names.TryGetValue(made, out var fresh)) tokens[d.Identifier] = fresh;
                else if (node is IdentifierNameSyntax use && model.GetSymbolInfo(use).Symbol is IParameterSymbol used && names.TryGetValue(used, out var other)) tokens[use.Identifier] = other;
            }
            result.Add(tree.WithRootAndOptions(root.ReplaceTokens(tokens.Keys, (t, _) => SyntaxFactory.Identifier(t.LeadingTrivia, tokens[t], t.TrailingTrivia)), tree.Options));
        }
        return any ? comp.RemoveAllSyntaxTrees().AddSyntaxTrees(result) : comp;
    }
    /// <summary>The Java name of a method. Java overrides whatever has the same name and parameters; C# only what says so.</summary>
    static string MethodName(IMethodSymbol m)
    {
        m = (m.ReducedFrom ?? m).OriginalDefinition;
        if (m.MethodKind == MethodKind.ExplicitInterfaceImplementation && m.ExplicitInterfaceImplementations.Length > 0) m = m.ExplicitInterfaceImplementations[0].OriginalDefinition;
        if (m.MethodKind == MethodKind.LocalFunction) return SafeId(m.Name) + "_at" + m.DeclaringSyntaxReferences[0].Span.Start;
        var root = m;
        while (root.OverriddenMethod != null) root = root.OverriddenMethod.OriginalDefinition;
        if (!_userTypes.Contains(root.ContainingType) || root.IsImplicitlyDeclared && root.Name == "Equals")
            return m.Name == "ToString" ? "toString" : m.Name == "GetHashCode" ? "hashCode" : m.Name == "Equals" ? "equals" : SafeId(m.Name);
        if (root.Name == "CompareTo" && root.Parameters.Length == 1 && root.ContainingType.Interfaces.Any(i => IsOrder(i, root.ContainingType))
            && SymbolEqualityComparer.Default.Equals(root.Parameters[0].Type, root.ContainingType)) return "compareTo";
        if (!root.IsStatic || root.MethodKind == MethodKind.Ordinary)
            for (var b = root.ContainingType.BaseType; b != null; b = b.BaseType)
                if (b.OriginalDefinition.GetMembers(root.Name).OfType<IMethodSymbol>().Any(o => o.Parameters.Length == root.Parameters.Length && o.Parameters.Zip(root.Parameters, (x, y) => JavaType(x.Type) == JavaType(y.Type)).All(x => x)))
                    return SafeId(root.Name) + "_" + SafeId(root.ContainingType.Name);
        return SafeId(root.Name) + Twin(root, root.Parameters);
    }
    /// <summary>What tells a method or an indexer from an earlier one that has the same parameters once they are Java types: long and ulong
    /// are both long, and type arguments are erased.</summary>
    static string Twin(ISymbol member, ImmutableArray<IParameterSymbol> parameters)
    {
        if (member.ContainingType == null || member.ContainingType.TypeKind == TypeKind.Interface || !member.DeclaringSyntaxReferences.Any()) return "";
        string Erased(IParameterSymbol p) { var t = p.RefKind != RefKind.None && p.RefKind != RefKind.In ? "CsRef" : JavaType(p.Type); var at = t.IndexOf('<'); return at < 0 ? t : t.Substring(0, at) + t.Substring(t.LastIndexOf('>') + 1); }
        var mine = parameters.Select(Erased).ToList();
        foreach (var other in member.ContainingType.GetMembers(member.Name))
        {
            if (SymbolEqualityComparer.Default.Equals(other, member)) return "";
            var theirs = other is IMethodSymbol m ? m.Parameters : other is IPropertySymbol p ? p.Parameters : ImmutableArray<IParameterSymbol>.Empty;
            if (theirs.Length != parameters.Length || !theirs.Select(Erased).SequenceEqual(mine)) continue;
            if (member.ContainingType.AllInterfaces.SelectMany(i => i.GetMembers(member.Name)).Any(i => SymbolEqualityComparer.Default.Equals(member.ContainingType.FindImplementationForInterfaceMember(i), member))) return "";
            return "_" + string.Concat(string.Join("_", parameters.Select(p => p.Type.ToDisplayString(SymbolDisplayFormat.MinimallyQualifiedFormat))).Select(c => char.IsLetterOrDigit(c) ? c : '_'));
        }
        return "";
    }
    static string Item(IPropertySymbol indexer) { while (indexer.OverriddenProperty != null) indexer = indexer.OverriddenProperty; indexer = indexer.OriginalDefinition; return "_Item" + Twin(indexer, indexer.Parameters); }
    static string OperatorName(IMethodSymbol m) => m.MethodKind == MethodKind.Conversion ? "to_" + string.Concat(JavaType(m.ReturnType, true).Select(c => char.IsLetterOrDigit(c) ? c : '_')) + "_from_" + SafeId(m.Parameters[0].Type.Name) : m.Name;
    static IMethodSymbol UserOperator(ExpressionSyntax e)
        => _model.GetSymbolInfo(e).Symbol is IMethodSymbol m && m.MethodKind == MethodKind.UserDefinedOperator && _userTypes.Contains(m.ContainingType) ? m : null;

    // ---- values ----------------------------------------------------------------------------------------------------

    static ExpressionSyntax Inside(ExpressionSyntax e)
    {
        while (e is ParenthesizedExpressionSyntax p) e = p.Expression;
        return e;
    }
    /// <summary>A struct or a tuple: storing one stores a copy.</summary>
    static bool IsCopied(ITypeSymbol t) => t is INamedTypeSymbol n && (_structs.Contains(n) || n.IsTupleType);
    static bool IsFresh(ExpressionSyntax e)
    {
        e = Inside(e);
        if (e is InvocationExpressionSyntax) return _model.GetSymbolInfo(e).Symbol is IMethodSymbol m && (_userTypes.Contains(m.ContainingType) || m.MethodKind == MethodKind.DelegateInvoke);
        return !(e is IdentifierNameSyntax || e is MemberAccessExpressionSyntax || e is ElementAccessExpressionSyntax || e is ThisExpressionSyntax || e is CastExpressionSyntax || e is AssignmentExpressionSyntax);
    }
    static bool IsStored(ExpressionSyntax e)
    {
        SyntaxNode child = e, parent = e.Parent;
        while (parent is ParenthesizedExpressionSyntax) { child = parent; parent = parent.Parent; }
        if (e.Parent is ParenthesizedExpressionSyntax || e is IdentifierNameSyntax && _model.GetSymbolInfo(e).Symbol is ITypeSymbol) return false;   // the parentheses are asked too
        if (parent is MemberAccessExpressionSyntax || parent is ConditionalAccessExpressionSyntax || parent is ExpressionStatementSyntax || parent is IsPatternExpressionSyntax || parent is WithExpressionSyntax) return false;
        if (parent is AssignmentExpressionSyntax a && a.Left == child) return false;
        if (parent is TupleExpressionSyntax || parent is ArgumentSyntax arg && arg.Parent is TupleExpressionSyntax t && t.Parent is AssignmentExpressionSyntax into && into.Left == t) return !(parent.Parent is AssignmentExpressionSyntax);
        return !(parent is ArgumentSyntax by && !by.RefKindKeyword.IsKind(SyntaxKind.None));
    }

    /// <summary>Code that evaluates e and code for its value afterwards.</summary>
    static Tuple<string, string> Once(ExpressionSyntax e, string type = null)
    {
        var code = EmitExpr(e);
        if (IsRepeatable(e)) return Tuple.Create(code, code);
        var name = "_v" + (++_tmp);
        _hoist.Add((type ?? JavaType(_model.GetTypeInfo(e).Type, true)) + " " + name + " = null;");
        return Tuple.Create("(" + name + " = " + code + ")", name);
    }

    static bool MayBeBoxed(ExpressionSyntax e)
    {
        e = Inside(e);
        if (e is LiteralExpressionSyntax || e is BinaryExpressionSyntax || e is CastExpressionSyntax || e is PrefixUnaryExpressionSyntax || e is PostfixUnaryExpressionSyntax) return false;
        if (_model.GetConstantValue(e).HasValue) return false;
        if (e is ElementAccessExpressionSyntax ea) return !(_model.GetTypeInfo(ea.Expression).Type is IArrayTypeSymbol) && Kind(_model.GetTypeInfo(ea.Expression).Type) != SpecialType.System_String;
        var sym = _model.GetSymbolInfo(e).Symbol;
        if (e is IdentifierNameSyntax) return sym is ILocalSymbol l && _refOutLocals.Contains(l) || sym is IParameterSymbol p && (p.RefKind != RefKind.None || _boxedParams.Contains(p) || p.ContainingSymbol is IMethodSymbol f && f.MethodKind == MethodKind.AnonymousFunction)
            || sym is ILocalSymbol o && o.DeclaringSyntaxReferences.Any(d => d.GetSyntax() is SingleVariableDesignationSyntax);
        if (e is MemberAccessExpressionSyntax && (sym is IFieldSymbol || sym is IPropertySymbol)) return sym.ContainingType.IsGenericType || sym.ContainingType.IsTupleType;
        return true;
    }

    static bool IsChecked(SyntaxNode node)
    {
        for (; node != null; node = node.Parent)
        {
            if (node is CheckedExpressionSyntax e) return e.IsKind(SyntaxKind.CheckedExpression);
            if (node is CheckedStatementSyntax s) return s.IsKind(SyntaxKind.CheckedStatement);
        }
        return false;
    }

    /// <summary>A compile-time constant in the given type.</summary>
    static string ConstantCode(object v, ITypeSymbol type)
    {
        type = Bare(type);
        if (v == null) return type != null && type.IsValueType ? DefaultVal(type) : "null";
        if (type?.TypeKind == TypeKind.Enum) return SafeId(type.Name) + ".of(" + v + ")";
        switch (v)
        {
            case string s: return Json(s);
            case bool b: return b ? "true" : "false";
            case char c: return "(char)" + (int)c;
            case double d: return double.IsNaN(d) ? "Double.NaN" : double.IsInfinity(d) ? (d > 0 ? "Double.POSITIVE_INFINITY" : "Double.NEGATIVE_INFINITY") : d.ToString("R", System.Globalization.CultureInfo.InvariantCulture) + "d";
            case float f: return "(float)" + ((double)f).ToString("R", System.Globalization.CultureInfo.InvariantCulture) + "d";
            case decimal m: return "new java.math.BigDecimal(\"" + m.ToString(System.Globalization.CultureInfo.InvariantCulture) + "\")";
            case long l: return l == long.MinValue ? "Long.MIN_VALUE" : l + "L";
            case ulong u: return unchecked((long)u) + "L";
            case uint u: return u + "L";
            case int i: return i == int.MinValue ? "Integer.MIN_VALUE" : i.ToString();
        }
        return "(" + JavaType(type) + ")" + v;
    }

    /// <summary>The arguments of a call in the order of the parameters, with the constants of those left out.</summary>
    static List<string> Arguments(ArgumentListSyntax list, IMethodSymbol sym, SyntaxNode call)
    {
        var user = sym != null && (_userTypes.Contains(sym.ContainingType) || sym.MethodKind == MethodKind.LocalFunction);
        string One(ArgumentSyntax a, ITypeSymbol to)
        {
            if (a.RefKindKeyword.IsKind(SyntaxKind.RefKeyword) || a.RefKindKeyword.IsKind(SyntaxKind.OutKeyword))
            {
                if (_model.GetSymbolInfo(a.Expression).Symbol is IDiscardSymbol || a.Expression is DeclarationExpressionSyntax none && none.Designation is DiscardDesignationSyntax) return "new CsRuntime.CsRef<>()";
                if (a.Expression is IdentifierNameSyntax id && (_model.GetSymbolInfo(id).Symbol is ILocalSymbol l && _refOutLocals.Contains(l)
                    || _model.GetSymbolInfo(id).Symbol is IParameterSymbol p && (p.RefKind == RefKind.Ref || p.RefKind == RefKind.Out || _boxedParams.Contains(p)))) return SafeId(id.Identifier.Text);
                if (_places.TryGetValue(a, out var place)) return place;
                return a.Expression is DeclarationExpressionSyntax ? EmitExpr(a.Expression) : Refuse(a, "argument " + a);
            }
            return to == null ? EmitExpr(a.Expression) : EmitExprForType(a.Expression, to);
        }
        var given = list == null ? new List<ArgumentSyntax>() : list.Arguments.ToList();
        if (!user) return given.Select(a => One(a, null)).ToList();
        var codes = new string[sym.Parameters.Length];
        var tail = new List<string>();
        var last = -1;
        for (var i = 0; i < given.Count; i++)
        {
            var name = given[i].NameColon?.Name.Identifier.ValueText;
            var at = name == null ? Math.Min(i, codes.Length - 1) : sym.Parameters.ToList().FindIndex(p => p.Name == name);
            var parameter = sym.Parameters[at];
            if (at < last && !given.All(a => IsRepeatable(a.Expression) || _model.GetConstantValue(a.Expression).HasValue)) Refuse(given[i], "named argument " + name + " out of the declared order, which has effects");
            last = Math.Max(last, at);
            var type = parameter.Type;
            var source = _model.GetTypeInfo(given[i].Expression);
            if (parameter.IsParams && (i >= codes.Length || !(source.Type is IArrayTypeSymbol) && !(source.Type == null))) type = ((IArrayTypeSymbol)type).ElementType;
            if (parameter.IsParams) tail.Add(One(given[i], type)); else codes[at] = One(given[i], type);
        }
        for (var i = 0; i < codes.Length; i++)
            if (codes[i] == null && !sym.Parameters[i].IsParams)
            {
                if (sym.Parameters[i].HasExplicitDefaultValue && sym.Parameters[i].GetAttributes().Length == 0) codes[i] = ConstantCode(sym.Parameters[i].ExplicitDefaultValue, sym.Parameters[i].Type);
                else Refuse(call, "call without the argument " + sym.Parameters[i].Name);
            }
        var all = codes.Where(c => c != null).Concat(tail).ToList();
        if (sym.MethodKind == MethodKind.LocalFunction) all.AddRange(Captured(sym).Select(c => SafeId(c.Name)));
        return all;
    }

    static string EmitLifted(BinaryExpressionSyntax bin, string op, bool equality)
    {
        var lt = _model.GetTypeInfo(bin.Left);
        var rt = _model.GetTypeInfo(bin.Right);
        if (bin.Left.IsKind(SyntaxKind.NullLiteralExpression) || bin.Right.IsKind(SyntaxKind.NullLiteralExpression))
            return equality ? "(" + EmitExpr(bin.Left) + " " + op + " " + EmitExpr(bin.Right) + ")" : Refuse(bin, "expression " + bin);
        var common = Bare(lt.ConvertedType);
        if (!SymbolEqualityComparer.Default.Equals(common, Bare(rt.ConvertedType)) || !(IsNumber(common) || Kind(common) == SpecialType.System_Boolean || common.TypeKind == TypeKind.Enum)) return Refuse(bin, "expression with a nullable value " + bin);
        var box = JavaType(common, true);
        if (equality)
        {
            var same = Kind(common) == SpecialType.System_Double || Kind(common) == SpecialType.System_Single ? "CsRuntime.sameNumber(" : "Objects.equals(";
            return (op == "!=" ? "!" : "") + same + EmitExprForType(bin.Left, common) + ", " + EmitExprForType(bin.Right, common) + ")";
        }
        if (!IsNumber(common) || !IsRepeatable(bin.Right) && !_model.GetConstantValue(bin.Right).HasValue || IsChecked(bin)) return Refuse(bin, "expression with a nullable value " + bin);
        var left = Once(bin.Left);
        var right = EmitExpr(bin.Right);
        var tests = new List<string>();
        if (IsLifted(lt.Type)) tests.Add(left.Item1 + (Kind(_model.GetTypeInfo(bin).Type) == SpecialType.System_Boolean ? " != null" : " == null"));
        if (IsLifted(rt.Type)) tests.Add(right + (Kind(_model.GetTypeInfo(bin).Type) == SpecialType.System_Boolean ? " != null" : " == null"));
        var l = IsLifted(lt.Type) ? left.Item2 : left.Item1;
        if (Kind(_model.GetTypeInfo(bin).Type) == SpecialType.System_Boolean) return "(" + string.Join(" && ", tests) + " && " + l + " " + op + " " + right + ")";
        if (Kind(common) != SpecialType.System_Int32 && Kind(common) != SpecialType.System_Int64 && Kind(common) != SpecialType.System_Double) return Refuse(bin, "expression with a nullable value " + bin);
        var value = Kind(common) == SpecialType.System_Double ? "(double)(" + l + " " + op + " " + right + ")" : "(" + JavaType(common) + ")" + Arithmetic(Kind(common), op, l, right);
        return "(" + string.Join(" || ", tests) + " ? null : (" + box + ")(" + value + "))";
    }

    static string EmitSlice(ElementAccessExpressionSyntax ea, string obj, ExpressionSyntax index)
    {
        var type = _model.GetTypeInfo(ea.Expression).Type;
        var array = type as IArrayTypeSymbol;
        var list = type != null && type.ToDisplayString().StartsWith("System.Collections.Generic.List<");
        var known = Kind(type) == SpecialType.System_String || array != null && array.Rank == 1 && (!array.ElementType.IsValueType || new[] { "int", "long", "double", "char" }.Contains(JavaType(array.ElementType)) && Kind(array.ElementType) != SpecialType.System_Byte)
            || list && !(index is RangeExpressionSyntax);
        if (!known || ea.Parent is AssignmentExpressionSyntax a && a.Left == ea || ea.Parent is PostfixUnaryExpressionSyntax || ea.Parent is PrefixUnaryExpressionSyntax step && !step.IsKind(SyntaxKind.LogicalNotExpression) && !step.IsKind(SyntaxKind.UnaryMinusExpression))
            return Refuse(ea, "use of an index or range " + ea);
        string End(ExpressionSyntax e, bool right)
            => e == null ? (right ? "0, true" : "0, false") : e is PrefixUnaryExpressionSyntax p && p.IsKind(SyntaxKind.IndexExpression) ? EmitExpr(p.Operand) + ", true" : EmitExpr(e) + ", false";
        if (index is RangeExpressionSyntax range) return "CsRuntime.slice(" + obj + ", " + End(range.LeftOperand, false) + ", " + End(range.RightOperand, true) + ")";
        return "CsRuntime.last(" + obj + ", " + EmitExpr(((PrefixUnaryExpressionSyntax)index).Operand) + ")";
    }

    static string EmitWith(WithExpressionSyntax with)
    {
        var type = JavaType(_model.GetTypeInfo(with).Type);
        var name = "_w" + (++_tmp);
        var steps = new StringBuilder();
        foreach (var item in with.Initializer.Expressions)
        {
            if (!(item is AssignmentExpressionSyntax set) || !(set.Left is IdentifierNameSyntax to)) return Refuse(with, "with expression " + with);
            var value = EmitExprForType(set.Right, _model.GetTypeInfo(to).Type);
            steps.Append(name).Append(_model.GetSymbolInfo(to).Symbol is IPropertySymbol ? ".set_" + SafeId(to.Identifier.Text) + "(" + value + "); " : "." + SafeId(to.Identifier.Text) + " = " + value + "; ");
        }
        return "((Supplier<" + type + ">)(() -> { " + type + " " + name + " = " + EmitExpr(with.Expression) + ".copy(); " + steps + "return " + name + "; })).get()";
    }

    // ---- patterns --------------------------------------------------------------------------------------------------

    /// <summary>The class to test for. Refuses the ones that Java cannot tell from another.</summary>
    static string TestedType(ITypeSymbol t, SyntaxNode at)
    {
        t = Bare(t);
        if (t == null || t is ITypeParameterSymbol || IsUnsignedSmall(Kind(t)) || Kind(t) == SpecialType.System_UInt64 || t is INamedTypeSymbol g && g.IsGenericType && !_userTypes.Contains(g)
            || t.ToDisplayString() == "System.Exception" || t.TypeKind == TypeKind.Interface && !_userTypes.Contains(t as INamedTypeSymbol))
        {
            if (t?.ToDisplayString() == "System.Exception") return "CsRuntime.CsException";
            return Refuse(at, "test for the type " + t);
        }
        return JavaType(t, true);
    }

    static string EmitIs(IsPatternExpressionSyntax test)
    {
        var type = _model.GetTypeInfo(test.Expression).Type;
        if (test.Pattern is ConstantPatternSyntax c && c.Expression.IsKind(SyntaxKind.NullLiteralExpression)) return "(" + EmitExpr(test.Expression) + " == null)";
        if (test.Pattern is UnaryPatternSyntax u && u.Pattern is ConstantPatternSyntax n && n.Expression.IsKind(SyntaxKind.NullLiteralExpression)) return "(" + EmitExpr(test.Expression) + " != null)";
        return "(" + Matched(test.Pattern, test.Expression, type) + ")";
    }

    static string Matched(PatternSyntax pattern, ExpressionSyntax value, ITypeSymbol type)
    {
        if (IsRepeatable(value) || pattern is DeclarationPatternSyntax || pattern is TypePatternSyntax) return EmitPattern(pattern, "(" + EmitExpr(value) + ")", type);
        var kept = Once(value, "Object");
        return "CsRuntime.yes" + kept.Item1 + " && " + EmitPattern(pattern, kept.Item2, type);
    }

    static string EmitPattern(PatternSyntax pattern, string v, ITypeSymbol type)
    {
        var bare = Bare(type);
        var some = IsLifted(type) ? v + " != null && " : "";
        string Bound(VariableDesignationSyntax d)
        {
            if (d == null || d is DiscardDesignationSyntax) return "";
            if (!(d is SingleVariableDesignationSyntax) || _refOutLocals.Contains(_model.GetDeclaredSymbol(d) as ILocalSymbol)) Refuse(d, "variable of a pattern that a lambda captures and the program changes " + d);
            return " " + SafeId(d.ToString());
        }
        switch (pattern)
        {
            case DiscardPatternSyntax _: return "true";
            case ParenthesizedPatternSyntax p: return "(" + EmitPattern(p.Pattern, v, type) + ")";
            case UnaryPatternSyntax not: return "!(" + EmitPattern(not.Pattern, v, type) + ")";
            case BinaryPatternSyntax two:
            {
                var narrowed = two.IsKind(SyntaxKind.AndPattern) ? _model.GetTypeInfo(two.Right).Type ?? type : type;
                return "(" + EmitPattern(two.Left, v, type) + (two.IsKind(SyntaxKind.AndPattern) ? " && " : " || ") + EmitPattern(two.Right, v, narrowed) + ")";
            }
            case TypePatternSyntax t: return "(Object)" + v + " instanceof " + TestedType(_model.GetTypeInfo(t.Type).Type, t);
            case DeclarationPatternSyntax d: return "(Object)" + v + " instanceof " + TestedType(_model.GetTypeInfo(d.Type).Type, d) + Bound(d.Designation);
            case VarPatternSyntax any:
                if (any.Designation is DiscardDesignationSyntax) return "true";
                return type != null && type.IsValueType && !IsLifted(type) ? "(Object)" + v + " instanceof " + JavaType(type, true) + Bound(any.Designation) : Refuse(any, "pattern " + any);
            case ConstantPatternSyntax c:
            {
                if (c.Expression.IsKind(SyntaxKind.NullLiteralExpression)) return v + " == null";
                if (_model.GetSymbolInfo(c.Expression).Symbol is INamedTypeSymbol named) return "(Object)" + v + " instanceof " + TestedType(named, c);
                var constant = _model.GetConstantValue(c.Expression);
                var own = _model.GetTypeInfo(c.Expression).ConvertedType;
                if (own == null || Kind(own) == SpecialType.System_Object) own = _model.GetTypeInfo(c.Expression).Type;
                own = Bare(own);
                if (!constant.HasValue || Kind(own) == SpecialType.System_Decimal || Kind(own) == SpecialType.System_UInt64) return Refuse(c, "pattern " + c);
                if (own.TypeKind == TypeKind.Enum) return v + " == " + ConstantCode(constant.Value, own);
                if (Kind(own) == SpecialType.System_String) return "Objects.equals(" + v + ", " + EmitExpr(c.Expression) + ")";
                var number = _model.Compilation is CSharpCompilation && IsNumber(own) ? "(" + JavaType(own) + ")(" + ConstantCode(constant.Value, own) + ")" : ConstantCode(constant.Value, own);
                if (bare != null && bare.IsValueType) return some + "(" + JavaType(bare) + ")" + v + " == " + number;
                return "Objects.equals(" + v + ", " + number + ")";
            }
            case RelationalPatternSyntax than:
            {
                var limit = _model.GetConstantValue(than.Expression);
                var of = bare != null && bare.IsValueType ? bare : Bare(_model.GetTypeInfo(than.Expression).Type);
                if (!limit.HasValue || !IsNumber(of) || IsUnsignedSmall(Kind(of)) && !(bare != null && bare.IsValueType)) return Refuse(than, "pattern " + than);
                var test = bare != null && bare.IsValueType ? some : "(Object)" + v + " instanceof " + JavaType(of, true) + " && ";
                return test + "(" + JavaType(of) + ")" + v + " " + than.OperatorToken.Text + " " + ConstantCode(limit.Value, of);
            }
            case RecursivePatternSyntax parts:
            {
                var to = parts.Type != null ? _model.GetTypeInfo(parts.Type).Type : bare;
                var tuple = to is INamedTypeSymbol tt && tt.IsTupleType;
                var name = parts.Designation is SingleVariableDesignationSyntax ? Bound(parts.Designation).Trim() : "_p" + (++_tmp);
                var java = tuple || to is INamedTypeSymbol generic && generic.IsGenericType && parts.Type == null ? JavaType(to) : to is IArrayTypeSymbol ? JavaType(to) : TestedType(to, parts);
                var tests = new List<string>();
                if (java.IndexOf('<') >= 0)
                {
                    // Java cannot test for a class with type arguments; the static type has said it already.
                    if (parts.Designation != null) return Refuse(parts, "pattern " + parts);
                    tests.Add(v + " != null");
                    name = "((" + java + ")" + v + ")";
                }
                else tests.Add("(Object)" + v + " instanceof " + java + " " + name);
                void Part(PatternSyntax inner, string code, ITypeSymbol memberType)
                {
                    if (inner is DiscardPatternSyntax) return;
                    if (inner is ConstantPatternSyntax || inner is DeclarationPatternSyntax || inner is TypePatternSyntax || inner is RelationalPatternSyntax && !IsLifted(memberType) && memberType.IsValueType || inner is VarPatternSyntax)
                    {
                        tests.Add(EmitPattern(inner, "(" + code + ")", memberType));
                        return;
                    }
                    var kept = "_v" + (++_tmp);
                    _hoist.Add("Object " + kept + " = null;");
                    tests.Add("CsRuntime.yes(" + kept + " = " + code + ")");
                    tests.Add(EmitPattern(inner, kept, memberType));
                }
                if (parts.PositionalPatternClause != null)
                {
                    var subs = parts.PositionalPatternClause.Subpatterns;
                    var fields = tuple ? ((INamedTypeSymbol)to).TupleElements.Select((x, i) => Tuple.Create("Item" + (i + 1), x.Type)).ToList() : Positional(to)?.Select(x => Tuple.Create("get_" + SafeId(x.Name) + "()", x.Type)).ToList();
                    if (fields == null || fields.Count != subs.Count) return Refuse(parts, "pattern " + parts);
                    for (var i = 0; i < subs.Count; i++) Part(subs[i].Pattern, name + "." + fields[i].Item1, fields[i].Item2);
                }
                if (parts.PropertyPatternClause != null)
                    foreach (var sub in parts.PropertyPatternClause.Subpatterns)
                    {
                        var member = sub.NameColon == null ? null : _model.GetSymbolInfo(sub.NameColon.Name).Symbol;
                        var owner = member?.ContainingType;
                        string code = null;
                        if (owner != null && owner.IsTupleType && member is IFieldSymbol item) code = name + "." + (item.CorrespondingTupleField ?? item).Name;
                        else if (owner != null && _userTypes.Contains(owner)) code = name + (member is IPropertySymbol ? ".get_" + SafeId(member.Name) + "()" : "." + SafeId(member.Name));
                        else if (member?.Name == "Length" && Kind(to) == SpecialType.System_String) code = name + ".length()";
                        else if (member?.Name == "Length" && to is IArrayTypeSymbol row && row.Rank == 1) code = name + ".length";
                        else if (member?.Name == "Count" && owner.ToDisplayString().StartsWith("System.Collections.Generic.")) code = name + ".size()";
                        if (code == null) return Refuse(sub, "pattern " + sub);
                        Part(sub.Pattern, code, member is IPropertySymbol ps ? ps.Type : ((IFieldSymbol)member).Type);
                    }
                return "(" + string.Join(" && ", tests) + ")";
            }
        }
        return Refuse(pattern, "pattern " + pattern);
    }

    /// <summary>The properties a record declares with its parameters.</summary>
    static List<IPropertySymbol> Positional(ITypeSymbol t)
    {
        if (!(t is INamedTypeSymbol n) || !n.IsRecord || !_userTypes.Contains(n)) return null;
        var list = n.DeclaringSyntaxReferences.Select(d => (d.GetSyntax() as RecordDeclarationSyntax)?.ParameterList).FirstOrDefault(x => x != null);
        return list?.Parameters.Select(p =>
        {
            for (var t = n; t != null; t = t.BaseType)
                if (t.OriginalDefinition.GetMembers(p.Identifier.ValueText).OfType<IPropertySymbol>().FirstOrDefault() is IPropertySymbol found) return found;
            return null;
        }).ToList();
    }

    static bool PlainSelector(ExpressionSyntax e)
    {
        var t = _model.GetTypeInfo(e).Type;
        if (t != null && t.TypeKind == TypeKind.Enum && _userTypes.Contains(t as INamedTypeSymbol)) return true;
        var java = JavaType(t);
        return java == "int" || java == "char" || java == "short" || java == "byte";
    }
    static bool PlainSwitch(SwitchStatementSyntax sw) => PlainSelector(sw.Expression) && sw.Sections.SelectMany(s => s.Labels).All(l => l is DefaultSwitchLabelSyntax || l is CaseSwitchLabelSyntax);
    static bool PlainSwitch(SwitchExpressionSyntax sx) => PlainSelector(sx.GoverningExpression) && sx.Arms.Any(a => a.Pattern is DiscardPatternSyntax)
        && sx.Arms.All(a => a.WhenClause == null && (a.Pattern is DiscardPatternSyntax || a.Pattern is ConstantPatternSyntax c && _model.GetConstantValue(c.Expression).HasValue));

    static string CaseLabel(ExpressionSyntax e)
    {
        var symbol = _model.GetSymbolInfo(e).Symbol;
        if (symbol is IFieldSymbol f && f.ContainingType.TypeKind == TypeKind.Enum) return SafeId(f.Name);
        var type = _model.GetTypeInfo(e).ConvertedType;
        if (type != null && type.TypeKind == TypeKind.Enum) return Refuse(e, "case label " + e);
        return e is LiteralExpressionSyntax ? EmitExpr(e) : ConstantCode(_model.GetConstantValue(e).Value, type);
    }

    static string EmitPatternSwitch(SwitchStatementSyntax sw, string ind)
    {
        var type = _model.GetTypeInfo(sw.Expression).Type;
        var name = "_s" + (++_tmp);
        var outer = _switchLabel;
        _switchLabel = "_switch" + _tmp;
        var leave = "break " + _switchLabel + ";\n";
        var sb = new StringBuilder(ind + _switchLabel + ": {\n" + ind + "    Object " + name + " = " + EmitExpr(sw.Expression) + ";\n");
        SwitchSectionSyntax other = null;
        var first = true;
        foreach (var section in sw.Sections)
        {
            if (section.Labels.Any(l => l is DefaultSwitchLabelSyntax)) { other = section; continue; }
            var tests = new List<string>();
            foreach (var label in section.Labels)
            {
                if (label is CasePatternSwitchLabelSyntax p) tests.Add(EmitPattern(p.Pattern, name, type) + (p.WhenClause != null ? " && " + "(" + EmitExpr(p.WhenClause.Condition) + ")" : ""));
                else tests.Add(CaseTest(((CaseSwitchLabelSyntax)label).Value, type, name));
            }
            sb.Append(first ? ind + "    " : "").Append("if (").Append(tests.Count == 1 ? tests[0] : string.Join(" || ", tests.Select(t => "(" + t + ")"))).Append(") {\n").Append(Section(section)).Append(ind).Append("    } else ");
            first = false;
        }
        sb.Append(first ? ind + "    " : "").Append("{\n").Append(other == null ? "" : Section(other)).Append(ind).Append("    }\n").Append(ind).Append("}\n");
        _switchLabel = outer;
        return sb.ToString();

        string Section(SwitchSectionSyntax s)
        {
            var body = EmitBlockBody(s.Statements, ind + "        ");
            var end = ind + "        " + leave;
            return body.EndsWith(end) ? body.Substring(0, body.Length - end.Length) : body;
        }
    }
    // ``case 5:`` has an expression where ``case > 5:`` has a pattern.
    static string CaseTest(ExpressionSyntax value, ITypeSymbol type, string v)
    {
        var constant = _model.GetConstantValue(value);
        var own = Bare(_model.GetTypeInfo(value).ConvertedType);
        if (own == null || Kind(own) == SpecialType.System_Object) own = _model.GetTypeInfo(value).Type;
        var bare = Bare(type);
        if (value.IsKind(SyntaxKind.NullLiteralExpression)) return v + " == null";
        if (!constant.HasValue || Kind(own) == SpecialType.System_Decimal || Kind(own) == SpecialType.System_UInt64) return Refuse(value, "case label " + value);
        if (own.TypeKind == TypeKind.Enum) return v + " == " + ConstantCode(constant.Value, own);
        if (bare != null && bare.IsValueType) return (IsLifted(type) ? v + " != null && " : "") + "(" + JavaType(bare) + ")" + v + " == " + ConstantCode(constant.Value, own);
        return "Objects.equals(" + v + ", " + ConstantCode(constant.Value, own) + ")";
    }

    static string EmitPatternChoice(SwitchExpressionSyntax sx)
    {
        var type = _model.GetTypeInfo(sx.GoverningExpression).Type;
        var kept = IsRepeatable(sx.GoverningExpression) ? null : Once(sx.GoverningExpression, "Object");
        var v = kept?.Item2 ?? "(" + EmitExpr(sx.GoverningExpression) + ")";
        var sb = new StringBuilder("(");
        var first = kept == null ? "" : "CsRuntime.yes" + kept.Item1 + " && ";
        var closed = false;
        foreach (var arm in sx.Arms)
        {
            if (arm.WhenClause == null && arm.Pattern is DiscardPatternSyntax && first == "")
            {
                sb.Append(EmitArm(arm.Expression));
                closed = true;
                break;
            }
            sb.Append(first).Append(EmitPattern(arm.Pattern, v, type)).Append(arm.WhenClause != null ? " && (" + EmitExpr(arm.WhenClause.Condition) + ")" : "").Append(" ? ").Append(EmitArm(arm.Expression)).Append(" : ");
            first = "";
        }
        var result = _model.GetTypeInfo(sx);
        if (!closed) sb.Append("CsRuntime.<").Append(JavaType(result.ConvertedType ?? result.Type, true)).Append(">noMatch(").Append(v).Append(")");
        return sb.Append(")").ToString();
    }

    // ---- statements ------------------------------------------------------------------------------------------------

    static string EmitLoopBody(StatementSyntax st, string ind)
    {
        var label = _switchLabel;
        _switchLabel = null;
        var code = EmitStmtBody(st, ind);
        _switchLabel = label;
        return code;
    }

    static string EmitBody(BlockSyntax body, SeparatedSyntaxList<ParameterSyntax> parameters, string ind)
    {
        var sb = new StringBuilder();
        foreach (var p in parameters)
            if (_model.GetDeclaredSymbol(p) is IParameterSymbol s && _boxedParams.Contains(s))
                sb.Append(ind).Append("CsRuntime.CsRef<").Append(JavaType(s.Type, true)).Append("> ").Append(SafeId(s.Name)).Append(" = new CsRuntime.CsRef<>(").Append(SafeId(s.Name)).Append("_in);\n");
        return sb.Append(EmitBlockBody(body.Statements, ind)).ToString();
    }

    static string EmitReturn(ExpressionSyntax e, bool nothing)
    {
        var outer = _hoist;
        _hoist = new List<string>();
        var code = nothing ? EmitExpr(e) : EmitExprForType(e, _model.GetTypeInfo(e).ConvertedType);
        code = string.Concat(_hoist.Select(x => x + " ")) + (nothing ? "" : "return ") + code + ";";
        _hoist = outer;
        return code;
    }

    /// <summary>Handlers. Java's own exceptions stand for .NET ones, so most handlers look at the .NET exception first.</summary>
    static string EmitCatches(SyntaxList<CatchClauseSyntax> catches, string ind)
    {
        ITypeSymbol Type(CatchClauseSyntax c) => c.Declaration == null ? null : _model.GetTypeInfo(c.Declaration.Type).Type;
        string Name(CatchClauseSyntax c) => c.Declaration == null || c.Declaration.Identifier.Text == "" ? null : SafeId(c.Declaration.Identifier.Text);
        bool Every(CatchClauseSyntax c) => c.Declaration == null || Type(c).ToDisplayString() == "System.Exception";
        bool Again(CatchClauseSyntax c) => c.Block.DescendantNodes(n => !(n is CatchClauseSyntax)).OfType<ThrowStatementSyntax>().Any(t => t.Expression == null);
        var before = _caught;
        var sb = new StringBuilder();
        if (catches.All(c => c.Filter == null && (Every(c) && Name(c) == null && !Again(c) || _userTypes.Contains(Type(c) as INamedTypeSymbol))))
        {
            foreach (var c in catches)
            {
                _caught = Name(c) ?? "_e" + (++_tmp);
                sb.Append(ind).Append("catch (").Append(Every(c) ? "Exception" : JavaType(Type(c))).Append(" ").Append(_caught).Append(") {\n").Append(EmitBlockBody(c.Block.Statements, ind + "    ")).Append(ind).Append("}\n");
            }
            _caught = before;
            return sb.ToString();
        }
        if (catches.Count == 0) return "";
        var raw = "_e" + (++_tmp);
        _caught = "_x" + _tmp;
        var x = _caught;
        string Rest(int i, string at)
        {
            if (i == catches.Count) return at + "throw " + x + ";\n";
            var c = catches[i];
            var filter = c.Filter == null ? null : "(" + EmitExpr(c.Filter.FilterExpression) + ")";
            var body = EmitBlockBody(c.Block.Statements, at + (Every(c) && filter == null ? "" : "    "));
            var declared = Every(c) && Name(c) != null ? at + "CsRuntime.CsException " + Name(c) + " = " + x + ";\n" : "";
            if (Every(c) && filter == null) return declared + body;
            var test = Every(c) ? filter : x + " instanceof " + JavaType(Type(c)) + " " + (Name(c) ?? "_e" + (++_tmp)) + (filter == null ? "" : " && " + filter);
            return declared + at + "if (" + test + ") {\n" + body + at + "} else {\n" + Rest(i + 1, at + "    ") + at + "}\n";
        }
        sb.Append(ind).Append("catch (RuntimeException ").Append(raw).Append(") {\n").Append(ind).Append("    CsRuntime.CsException ").Append(x).Append(" = CsRuntime.caught(").Append(raw).Append(");\n");
        sb.Append(Rest(0, ind + "    ")).Append(ind).Append("}\n");
        _caught = before;
        return sb.ToString();
    }

    static List<Tuple<string, ITypeSymbol>> Parts(ITypeSymbol t, string v)
    {
        if (t is INamedTypeSymbol n && n.IsTupleType) return n.TupleElements.Select((x, i) => Tuple.Create(v + ".Item" + (i + 1), x.Type)).ToList();
        if (t is INamedTypeSymbol k && k.ToDisplayString().StartsWith("System.Collections.Generic.KeyValuePair<")) return new List<Tuple<string, ITypeSymbol>> { Tuple.Create(v + ".getKey()", k.TypeArguments[0]), Tuple.Create(v + ".getValue()", k.TypeArguments[1]) };
        return Positional(t)?.Select(p => Tuple.Create(v + ".get_" + SafeId(p.Name) + "()", p.Type)).ToList();
    }

    static string Declared(ILocalSymbol l, string value, string ind)
        => ind + (_refOutLocals.Contains(l) ? "CsRuntime.CsRef<" + JavaType(l.Type, true) + "> " + SafeId(l.Name) + " = new CsRuntime.CsRef<>(" + value + ")" : JavaType(l.Type) + " " + SafeId(l.Name) + " = " + value) + ";\n";

    static List<SyntaxNode> Targets(ExpressionSyntax left)
    {
        if (left is TupleExpressionSyntax t) return t.Arguments.Select(a => a.Expression is DeclarationExpressionSyntax d ? (SyntaxNode)d.Designation : a.Expression).ToList();
        return left is DeclarationExpressionSyntax all && all.Designation is ParenthesizedVariableDesignationSyntax p ? p.Variables.Cast<SyntaxNode>().ToList() : null;
    }

    static string EmitForEachParts(ForEachVariableStatementSyntax fe, string ind)
    {
        var targets = Targets(fe.Variable);
        var type = _model.GetForEachStatementInfo(fe).ElementType;
        var over = _model.GetTypeInfo(fe.Expression).Type;
        var item = "_p" + (++_tmp);
        var parts = Parts(type, item);
        if (targets == null || parts == null || parts.Count != targets.Count) { Refuse(fe, "foreach " + fe.Variable); return "\n"; }
        var iter = EmitExpr(fe.Expression) + (over is INamedTypeSymbol n && (n.Name == "Dictionary" || n.Name == "SortedDictionary") ? ".entrySet()" : "");
        var sb = new StringBuilder(ind + "for (" + JavaType(type) + " " + item + " : " + iter + ") {\n");
        for (var i = 0; i < targets.Count; i++)
            if (targets[i] is SingleVariableDesignationSyntax d) sb.Append(Declared((ILocalSymbol)_model.GetDeclaredSymbol(d), parts[i].Item1, ind + "    "));
            else if (!(targets[i] is DiscardDesignationSyntax)) Refuse(fe, "foreach " + fe.Variable);
        return sb.Append(EmitLoopBody(fe.Statement, ind + "    ")).Append(ind).Append("}\n").ToString();
    }

    static string EmitDeconstruction(AssignmentExpressionSyntax asg, string ind)
    {
        var targets = Targets(asg.Left);
        var sb = new StringBuilder();
        List<Tuple<string, ITypeSymbol>> parts;
        ITypeSymbol TypeOf(SyntaxNode t) => t is ExpressionSyntax e ? _model.GetTypeInfo(e).Type : (_model.GetDeclaredSymbol(t) as ILocalSymbol)?.Type;
        if (asg.Right is TupleExpressionSyntax right && targets != null && right.Arguments.Count == targets.Count)
        {
            parts = new List<Tuple<string, ITypeSymbol>>();
            for (var i = 0; i < targets.Count; i++)
            {
                var to = TypeOf(targets[i]) ?? _model.GetTypeInfo(right.Arguments[i].Expression).Type;
                var name = "_d" + (++_tmp);
                sb.Append(ind).Append(JavaType(to)).Append(" ").Append(name).Append(" = ").Append(EmitExprForType(right.Arguments[i].Expression, to)).Append(";\n");
                parts.Add(Tuple.Create(name, to));
            }
        }
        else
        {
            var type = _model.GetTypeInfo(asg.Right).Type;
            var name = "_d" + (++_tmp);
            parts = Parts(type, name);
            sb.Append(ind).Append(JavaType(type)).Append(" ").Append(name).Append(" = ").Append(EmitExpr(asg.Right)).Append(";\n");
        }
        if (targets == null || parts == null || parts.Count != targets.Count) { Refuse(asg, "assignment " + asg); return "\n"; }
        var changed = targets.OfType<IdentifierNameSyntax>().Select(x => x.Identifier.Text).ToList();
        for (var i = 0; i < targets.Count; i++)
        {
            var value = parts[i].Item1;
            var to = targets[i];
            var symbol = to is ExpressionSyntax ex ? _model.GetSymbolInfo(ex).Symbol : null;
            if (to is DiscardDesignationSyntax || symbol is IDiscardSymbol) continue;
            if (to is SingleVariableDesignationSyntax d) sb.Append(Declared((ILocalSymbol)_model.GetDeclaredSymbol(d), value, ind));
            else if (!SymbolEqualityComparer.Default.Equals(TypeOf(to), parts[i].Item2)) Refuse(asg, "assignment " + asg);
            else if (to is IdentifierNameSyntax id && symbol is IPropertySymbol own && _userTypes.Contains(own.ContainingType))
                sb.Append(ind).Append(own.IsStatic ? SafeId(own.ContainingType.Name) : "this").Append(own.SetMethod == null ? "._prop_" + SafeId(own.Name) + " = " + value : ".set_" + SafeId(own.Name) + "(" + value + ")").Append(";\n");
            else if (to is IdentifierNameSyntax || symbol is IFieldSymbol && IsRepeatable((ExpressionSyntax)to)) sb.Append(ind).Append(EmitExpr((ExpressionSyntax)to)).Append(" = ").Append(value).Append(";\n");
            else if (to is ElementAccessExpressionSyntax cell && IsRepeatable(cell.Expression) && cell.ArgumentList.Arguments.All(a => IsRepeatable(a.Expression))
                && !cell.ArgumentList.DescendantNodes().OfType<IdentifierNameSyntax>().Any(x => changed.Contains(x.Identifier.Text)) && _model.GetTypeInfo(cell.Expression).Type is ITypeSymbol holder
                && (holder is IArrayTypeSymbol array && array.ElementType.SpecialType != SpecialType.System_Byte || holder.ToDisplayString().StartsWith("System.Collections.Generic.List<")))
                sb.Append(ind).Append(EmitExpr(cell.Expression)).Append(holder is IArrayTypeSymbol ? string.Concat(cell.ArgumentList.Arguments.Select(a => "[" + EmitExpr(a.Expression) + "]")) + " = " + value
                    : ".set(" + EmitExpr(cell.ArgumentList.Arguments[0].Expression) + ", " + value + ")").Append(";\n");
            else Refuse(asg, "assignment " + asg);
        }
        return sb.ToString();
    }

    // ---- captured variables and local functions --------------------------------------------------------------------

    /// <summary>What becomes a Java lambda, which can only read variables that never change.</summary>
    static bool IsClosure(SyntaxNode n)
        => n is AnonymousFunctionExpressionSyntax || n is LocalFunctionStatementSyntax || n is WithExpressionSyntax || n is ConditionalAccessExpressionSyntax
           || n is BaseObjectCreationExpressionSyntax made && made.Initializer != null && made.Initializer.Expressions.Count > 0
              && !(_model.GetTypeInfo(made).Type?.ToDisplayString() is string t && (t.StartsWith("System.Collections.Generic.List<") || t.StartsWith("System.Collections.Generic.HashSet<")));

    static void FindBoxed(SyntaxNode root)
    {
        var captured = new HashSet<ISymbol>(SymbolEqualityComparer.Default);
        var written = new HashSet<ISymbol>(SymbolEqualityComparer.Default);
        foreach (var arg in root.DescendantNodes().OfType<ArgumentSyntax>())
            if (!arg.RefKindKeyword.IsKind(SyntaxKind.None) && !arg.RefKindKeyword.IsKind(SyntaxKind.InKeyword))
            {
                var s = arg.Expression is DeclarationExpressionSyntax d ? _model.GetDeclaredSymbol(d.Designation) : _model.GetSymbolInfo(arg.Expression).Symbol;
                if (s is ILocalSymbol l) _refOutLocals.Add(l);
                else if (s is IParameterSymbol p && p.RefKind == RefKind.None) _boxedParams.Add(p);
            }
        foreach (var id in root.DescendantNodes().OfType<IdentifierNameSyntax>())
        {
            var s = _model.GetSymbolInfo(id).Symbol;
            if (!(s is ILocalSymbol || s is IParameterSymbol) || s.DeclaringSyntaxReferences.Length == 0) continue;
            var home = s.DeclaringSyntaxReferences[0].Span;
            for (SyntaxNode n = id; n != null && !(n is MemberDeclarationSyntax); n = n.Parent)
                if (IsClosure(n) && !n.Span.Contains(home)) { captured.Add(s); break; }
            SyntaxNode top = id;
            while (top.Parent is ParenthesizedExpressionSyntax || top.Parent is ArgumentSyntax && top.Parent.Parent is TupleExpressionSyntax) top = top.Parent is ArgumentSyntax ? top.Parent.Parent : top.Parent;
            if (top.Parent is AssignmentExpressionSyntax a && a.Left == top || top.Parent is PostfixUnaryExpressionSyntax u && !u.IsKind(SyntaxKind.SuppressNullableWarningExpression)
                || top.Parent is PrefixUnaryExpressionSyntax q && (q.IsKind(SyntaxKind.PreIncrementExpression) || q.IsKind(SyntaxKind.PreDecrementExpression))) written.Add(s);
        }
        foreach (var s in captured.Where(written.Contains))
        {
            if (s is ILocalSymbol l) _refOutLocals.Add(l);
            else if (s is IParameterSymbol p && p.RefKind == RefKind.None) _boxedParams.Add(p);
        }
    }

    /// <summary>The variables around a local function that it uses itself or through other local functions; they become parameters.</summary>
    static List<ISymbol> Captured(IMethodSymbol function)
    {
        var found = new List<ISymbol>();
        var seen = new HashSet<ISymbol>(SymbolEqualityComparer.Default);
        void Visit(IMethodSymbol f)
        {
            f = f.OriginalDefinition;
            if (!seen.Add(f)) return;
            var node = f.DeclaringSyntaxReferences[0].GetSyntax();
            foreach (var id in node.DescendantNodes().OfType<IdentifierNameSyntax>())
            {
                var s = _model.GetSymbolInfo(id).Symbol;
                if (s is IMethodSymbol m && m.MethodKind == MethodKind.LocalFunction) Visit(m);
                if ((s is ILocalSymbol || s is IParameterSymbol) && s.DeclaringSyntaxReferences.Length > 0 && !found.Contains(s, SymbolEqualityComparer.Default)
                    && !node.Span.Contains(s.DeclaringSyntaxReferences[0].Span) && !function.DeclaringSyntaxReferences[0].Span.Contains(s.DeclaringSyntaxReferences[0].Span)) found.Add(s);
            }
        }
        Visit(function);
        return found.OrderBy(s => s.DeclaringSyntaxReferences[0].Span.Start).ToList();
    }

    static string EmitLocalFunction(LocalFunctionStatementSyntax f)
    {
        var symbol = (IMethodSymbol)_model.GetDeclaredSymbol(f);
        if (symbol.IsAsync) Refuse(f, "async function " + symbol.Name);
        var instance = f.Ancestors().OfType<MemberDeclarationSyntax>().Where(m => !(m is GlobalStatementSyntax)).Select(m => _model.GetDeclaredSymbol(m)).FirstOrDefault(m => m != null && !(m is ITypeSymbol));
        var parameters = EmitParams(f.ParameterList.Parameters);
        foreach (var c in Captured(symbol))
        {
            var type = c is ILocalSymbol l ? l.Type : ((IParameterSymbol)c).Type;
            var box = c is ILocalSymbol o && _refOutLocals.Contains(o) || c is IParameterSymbol p && (p.RefKind != RefKind.None || _boxedParams.Contains(p));
            parameters.Add((box ? "CsRuntime.CsRef<" + JavaType(type, true) + ">" : JavaType(type)) + " " + SafeId(c.Name));
        }
        if (symbol.Parameters.Any(p => p.IsParams) && Captured(symbol).Count > 0) Refuse(f, "function " + symbol.Name + " with params that uses variables around it");
        var label = _switchLabel;
        var caught = _caught;
        _switchLabel = null;
        var generic = symbol.TypeParameters.Length > 0 ? "<" + string.Join(", ", symbol.TypeParameters.Select(TypeParameter)) + "> " : "";
        var head = "    private " + (instance != null && !instance.IsStatic ? "" : "static ") + generic + JavaType(symbol.ReturnType) + " " + MethodName(symbol) + "(" + string.Join(", ", parameters) + ")";
        _lifted.Add(head + (f.Body != null ? " {\n" + EmitBody(f.Body, f.ParameterList.Parameters, "        ") + "    }\n" : " { " + EmitReturn(f.ExpressionBody.Expression, symbol.ReturnsVoid) + " }\n"));
        _switchLabel = label;
        _caught = caught;
        return "";
    }

    static string EmitTopLevel(string name, CompilationUnitSyntax root)
    {
        var statements = root.Members.OfType<GlobalStatementSyntax>().Select(g => g.Statement).ToList();
        var sb = new StringBuilder("public class " + name + " {\n    public static void main(String[] args) {\n");
        foreach (var g in root.Members.OfType<GlobalStatementSyntax>())
        {
            if (g.DescendantNodes(n => !(n is AnonymousFunctionExpressionSyntax || n is LocalFunctionStatementSyntax)).OfType<ReturnStatementSyntax>().Any(r => r.Expression != null)) Refuse(g, "exit code of top-level statements");
        }
        sb.Append(EmitBlockBody(statements, "        "));
        sb.Append("    }\n");
        foreach (var lifted in _lifted) sb.Append(lifted);
        _lifted.Clear();
        return sb.Append("}\n").ToString();
    }

    // ---- records and identity --------------------------------------------------------------------------------------

    static string EmitRecord(TypeDeclarationSyntax td, INamedTypeSymbol sym, string name, string ind, List<Tuple<string, ITypeSymbol>> fields)
    {
        var sb = new StringBuilder();
        var record = (RecordDeclarationSyntax)td;
        if (record.ParameterList != null)
        {
            var given = Positional(sym);
            if (given.Contains(null)) return Refuse(td, "record " + name);
            given = given.Where(p => SymbolEqualityComparer.Default.Equals(p.ContainingType, sym)).ToList();   // the others belong to the base record
            foreach (var p in given.Where(p => p.DeclaringSyntaxReferences.Any(d => d.GetSyntax() is ParameterSyntax)))
            {
                var type = JavaType(p.Type);
                var id = SafeId(p.Name);
                fields.Add(Tuple.Create("_prop_" + id, p.Type));
                sb.Append(ind).Append("    private ").Append(type).Append(" _prop_").Append(id).Append(";\n");
                sb.Append(ind).Append("    public ").Append(type).Append(" get_").Append(id).Append("() { return this._prop_").Append(id).Append("; }\n");
                sb.Append(ind).Append("    public void set_").Append(id).Append("(").Append(type).Append(" value) { this._prop_").Append(id).Append(" = value; }\n");
            }
            if (given.Any(p => !p.DeclaringSyntaxReferences.Any(d => d.GetSyntax() is ParameterSyntax))) Refuse(td, "record that declares one of its parameters again " + name);
            sb.Append(ind).Append("    public ").Append(name).Append("(").Append(string.Join(", ", EmitParams(record.ParameterList.Parameters))).Append(") {\n");
            if (record.BaseList?.Types.FirstOrDefault() is PrimaryConstructorBaseTypeSyntax above)
                sb.Append(ind).Append("        super(").Append(string.Join(", ", Arguments(above.ArgumentList, _model.GetSymbolInfo(above).Symbol as IMethodSymbol, above))).Append(");\n");
            foreach (var p in given) sb.Append(ind).Append("        this._prop_").Append(SafeId(p.Name)).Append(" = ").Append(SafeId(p.Name)).Append(";\n");
            sb.Append(ind).Append("    }\n");
        }
        else if (record.BaseList?.Types.FirstOrDefault() is PrimaryConstructorBaseTypeSyntax) Refuse(td, "record " + name);
        return sb.ToString();
    }

    static string EmitIdentity(INamedTypeSymbol sym, string name, string ind, bool isStruct, List<Tuple<string, ITypeSymbol>> fields)
    {
        if (sym.IsStatic || IsException(sym)) return "";
        var sb = new StringBuilder();
        bool Own(INamedTypeSymbol t, string method, int count) => t.GetMembers(method).OfType<IMethodSymbol>().Any(m => m.IsOverride && !m.IsImplicitlyDeclared && m.Parameters.Length == count);
        var above = sym.BaseType != null && _userTypes.Contains(sym.BaseType) ? sym.BaseType.OriginalDefinition : null;
        var type = name + (AllTypeParameters(sym).Count == 0 ? "" : "<" + string.Join(", ", AllTypeParameters(sym).Select(p => "?")) + ">");
        void Line(string text) => sb.Append(ind).Append("    ").Append(text).Append("\n");
        // Fields as the class declares them: name in Java, name shown, type.
        var own = new List<Tuple<string, ITypeSymbol>>();
        foreach (var f in sym.GetMembers().OfType<IFieldSymbol>().Where(f => !f.IsStatic)) own.Add(Tuple.Create(f.AssociatedSymbol is IPropertySymbol p ? "_prop_" + SafeId(p.Name) : SafeId(f.Name), f.Type));
        if (sym.IsRecord || isStruct)
        {
            if (!Own(sym, "Equals", 1) && !(sym.IsRecord && sym.GetMembers("Equals").OfType<IMethodSymbol>().Any(m => !m.IsImplicitlyDeclared)))
            {
                var tests = own.Select(f => " && Objects.equals(this." + f.Item1 + ", o." + f.Item1 + ")");
                Line("@Override public boolean equals(Object other) {");
                Line("    if (other == null || other.getClass() != getClass()) return false;");
                if (own.Count > 0) Line("    " + type + " o = (" + type + ") other;");
                Line("    return " + (above != null ? "super.equals(other)" : "true") + string.Concat(tests) + ";");
                Line("}");
                Line("@Override public int hashCode() { return Objects.hash(" + string.Join(", ", own.Select(f => "this." + f.Item1)) + "); }");
            }
            else if (sym.IsRecord) _errors.Add("unsupported record with an Equals of its own: " + sym);
        }
        else if (!Own(sym, "Equals", 1) && sym.Interfaces.Any(i => i.OriginalDefinition.ToDisplayString().StartsWith("System.IEquatable<") && SymbolEqualityComparer.Default.Equals(i.TypeArguments[0], sym)))
            Line("@Override public boolean equals(Object other) { return other instanceof " + name + " o && Equals(o); }");
        if (sym.IsRecord && !isStruct)
        {
            Line("@SuppressWarnings(\"unchecked\") public " + name + TypeParameters(sym) + " copy() {");
            Line("    try { return (" + name + TypeParameters(sym) + ") super.clone(); } catch (CloneNotSupportedException e) { throw new AssertionError(e); }");
            Line("}");
        }
        if (sym.IsRecord && !Own(sym, "ToString", 0))
        {
            var shown = sym.GetMembers().Where(m => !m.IsStatic && m.DeclaredAccessibility == Accessibility.Public && !m.IsImplicitlyDeclared && (m is IFieldSymbol || m is IPropertySymbol q && !q.IsIndexer && !q.IsOverride))
                .Select(m => "\"" + m.Name + " = \" + CsRuntime.str(this." + (m is IPropertySymbol ? "get_" + SafeId(m.Name) + "()" : SafeId(m.Name)) + ")").ToList();
            var text = string.Join(" + \", \" + ", shown);
            if (above != null) text = "CsRuntime.joined(super.members_(), " + (text == "" ? "\"\"" : text) + ")";
            Line("protected String members_() { return " + (text == "" ? "\"\"" : text) + "; }");
            Line("@Override public String toString() { return CsRuntime.shown(\"" + sym.Name + "\", members_()); }");
        }
        else if (!sym.IsRecord)
        {
            var given = false;
            for (var t = sym; t != null && _userTypes.Contains(t); t = t.BaseType?.OriginalDefinition) given |= Own(t, "ToString", 0);
            var entry = _model.Compilation.GetEntryPoint(default);
            if (!given && !(entry != null && SymbolEqualityComparer.Default.Equals(entry.ContainingType, sym) && !_model.SyntaxTree.GetRoot().DescendantNodes().OfType<BaseObjectCreationExpressionSyntax>().Any(n => SymbolEqualityComparer.Default.Equals(_model.GetTypeInfo(n).Type, sym))))
                Line("@Override public String toString() { return " + (AllTypeParameters(sym).Count > 0 ? "CsRuntime.trap(\"the name of generic type " + sym.Name + "\")" : Json(Qualified(sym))) + "; }");
        }
        foreach (var p in sym.GetMembers().OfType<IPropertySymbol>().Where(p => !p.IsOverride && !p.IsImplicitlyDeclared))
            for (var b = above; b != null && _userTypes.Contains(b); b = b.BaseType?.OriginalDefinition)
                if (b.GetMembers(p.Name).OfType<IPropertySymbol>().Any(q => !q.IsStatic)) _errors.Add("unsupported property " + p + ", which hides one of its base class");
        return sb.ToString();
    }
    static string Qualified(INamedTypeSymbol t)
        => t.ContainingType != null ? Qualified(t.ContainingType) + "+" + t.MetadataName : t.ContainingNamespace == null || t.ContainingNamespace.IsGlobalNamespace ? t.MetadataName : t.ContainingNamespace.ToDisplayString() + "." + t.MetadataName;

    /// <summary>Whether the code reads ``(...).member``, which Java accepts as a statement when it is a call or an assignment.</summary>
    static bool IsMemberOfGroup(string code)
    {
        var depth = 0;
        for (var i = 0; i < code.Length; i++)
        {
            if (code[i] == '"' || code[i] == '\'')
            {
                var quote = code[i];
                for (i++; i < code.Length && code[i] != quote; i++) if (code[i] == '\\') i++;
            }
            else if (code[i] == '(') depth++;
            else if (code[i] == ')' && --depth == 0) return i + 1 < code.Length && code[i + 1] == '.';
        }
        return false;
    }

    // ---- references to array elements and fields -------------------------------------------------------------------

    static readonly Dictionary<ArgumentSyntax, string> _places = new Dictionary<ArgumentSyntax, string>();

    /// <summary>
    /// ``Swap(ref a[i], ref a[j]);`` through references that are written back. That is only the same when nobody can look
    /// at the places meanwhile, so the method may use nothing but its own parameters and locals.
    /// </summary>
    static string EmitByReference(InvocationExpressionSyntax call, string ind)
    {
        if (!(_model.GetSymbolInfo(call).Symbol is IMethodSymbol sym)) return null;
        var refs = call.ArgumentList.Arguments.Where(a => a.RefKindKeyword.IsKind(SyntaxKind.RefKeyword) || a.RefKindKeyword.IsKind(SyntaxKind.OutKeyword)).Where(a =>
        {
            var e = a.Expression;
            if (e is ElementAccessExpressionSyntax cell) return _model.GetTypeInfo(cell.Expression).Type is IArrayTypeSymbol array && array.Rank == 1 && Kind(array.ElementType) != SpecialType.System_Byte && IsRepeatable(cell.Expression) && cell.ArgumentList.Arguments.All(x => IsRepeatable(x.Expression) || IsPlainSum(x.Expression));
            return _model.GetSymbolInfo(e).Symbol is IFieldSymbol f && _userTypes.Contains(f.ContainingType) && (e is IdentifierNameSyntax || e is MemberAccessExpressionSyntax m && (IsRepeatable(m.Expression) || f.IsStatic));
        }).ToList();
        if (sym.ContainingType?.ToDisplayString() == "System.Array" && sym.Name == "Resize")
        {
            var target = call.ArgumentList.Arguments[0].Expression;
            if (refs.Count == 0 && !(target is IdentifierNameSyntax) || Kind(sym.TypeArguments[0]) == SpecialType.System_Decimal || IsCopied(sym.TypeArguments[0]) || sym.TypeArguments[0].TypeKind == TypeKind.Enum) return null;
            var place = EmitExpr(target);
            return ind + place + " = CsRuntime.resized(" + place + ", " + EmitExpr(call.ArgumentList.Arguments[1].Expression) + ");\n";
        }
        if (refs.Count == 0 || !_userTypes.Contains(sym.ContainingType) || sym.IsVirtual || sym.IsAbstract || sym.IsOverride) return null;
        if (!(sym.OriginalDefinition.DeclaringSyntaxReferences.FirstOrDefault()?.GetSyntax() is MethodDeclarationSyntax made) || made.SyntaxTree != call.SyntaxTree) return null;
        foreach (var node in made.DescendantNodes())
        {
            if (node is InvocationExpressionSyntax || node is ObjectCreationExpressionSyntax || node is ElementAccessExpressionSyntax || node is MemberAccessExpressionSyntax || node is AnonymousFunctionExpressionSyntax || node is LocalFunctionStatementSyntax) return null;
            if (node is IdentifierNameSyntax used && !(_model.GetSymbolInfo(used).Symbol is ILocalSymbol || _model.GetSymbolInfo(used).Symbol is IParameterSymbol || _model.GetSymbolInfo(used).Symbol is ITypeSymbol)) return null;
        }
        // The other arguments must not change a place after it is read.
        if (!call.ArgumentList.Arguments.All(a => refs.Contains(a) || a.RefKindKeyword.IsKind(SyntaxKind.None) && (IsRepeatable(a.Expression) || _model.GetConstantValue(a.Expression).HasValue) || a.Expression is IdentifierNameSyntax)) return null;
        var fields = refs.Select(a => _model.GetSymbolInfo(a.Expression).Symbol).OfType<IFieldSymbol>().ToList();
        if (fields.Distinct<ISymbol>(SymbolEqualityComparer.Default).Count() != fields.Count) return null;
        var open = new StringBuilder();
        var back = new StringBuilder();
        var cells = new List<Tuple<string, string, string>>();
        foreach (var a in refs)
        {
            var type = _model.GetTypeInfo(a.Expression).Type;
            var name = "_r" + ++_tmp;
            var declared = "CsRuntime.CsRef<" + JavaType(type, true) + "> " + name + " = ";
            if (a.Expression is ElementAccessExpressionSyntax cell)
            {
                var array = EmitExpr(cell.Expression);
                open.Append(ind).Append("    int ").Append(name).Append("_i = ").Append(EmitExpr(cell.ArgumentList.Arguments[0].Expression)).Append(";\n");
                // Two references to one element are one reference.
                var same = string.Concat(cells.Select(c => "(Object) " + c.Item2 + " == " + array + " && " + c.Item3 + " == " + name + "_i ? (CsRuntime.CsRef<" + JavaType(type, true) + ">) (Object) " + c.Item1 + " : "));
                open.Append(ind).Append("    ").Append(declared).Append(same).Append("new CsRuntime.CsRef<>(").Append(array).Append("[").Append(name).Append("_i]);\n");
                back.Append(ind).Append("        ").Append(array).Append("[").Append(name).Append("_i] = ").Append(name).Append(".value;\n");
                cells.Add(Tuple.Create(name, array, name + "_i"));
            }
            else
            {
                var place = EmitExpr(a.Expression);
                open.Append(ind).Append("    ").Append(declared).Append("new CsRuntime.CsRef<>(").Append(place).Append(");\n");
                back.Append(ind).Append("        ").Append(place).Append(" = ").Append(name).Append(".value;\n");
            }
            _places[a] = name;
        }
        return ind + "{\n" + open + ind + "    try {\n" + ind + "        " + EmitExpr(call) + ";\n" + ind + "    } finally {\n" + back + ind + "    }\n" + ind + "}\n";
    }
    /// <summary>``i + 1`` and the like: no effects, though not a single name.</summary>
    static bool IsPlainSum(ExpressionSyntax e) => e is BinaryExpressionSyntax b && (b.IsKind(SyntaxKind.AddExpression) || b.IsKind(SyntaxKind.SubtractExpression))
        && (IsRepeatable(b.Left) || b.Left is LiteralExpressionSyntax || IsPlainSum(b.Left)) && (IsRepeatable(b.Right) || b.Right is LiteralExpressionSyntax || IsPlainSum(b.Right));

    // ---- queries ---------------------------------------------------------------------------------------------------

    /// <summary>An expression as something to enumerate.</summary>
    static string Sequence(ExpressionSyntax e)
    {
        while (e is ParenthesizedExpressionSyntax inner) e = inner.Expression;
        var before = _rawSequence;
        _rawSequence = e;
        try { return AsSequence(e, EmitExpr(e)); }
        finally { _rawSequence = before; }
    }
    static ExpressionSyntax _rawSequence;   // the array that Sequence wraps itself
    static string AsSequence(ExpressionSyntax e, string code)
    {
        var type = _model.GetTypeInfo(e).Type;
        if (type is IArrayTypeSymbol array)
        {
            if (array.Rank > 1 || Kind(array.ElementType) == SpecialType.System_Byte || !new[] { "int", "long", "double", "char", "boolean" }.Contains(JavaType(array.ElementType)) && array.ElementType.IsValueType && JavaType(array.ElementType) != JavaType(array.ElementType, true))
                return Refuse(e, "query of an array of " + array.ElementType);
            return "CsRuntime.CsLinq.of(" + (IsMaybeValue(array.ElementType) ? "CsRuntime.whole(" + code + ")" : code) + ")";
        }
        if (Kind(type) == SpecialType.System_String) return "CsRuntime.CsLinq.of(" + code + ")";
        return type is INamedTypeSymbol n && n.IsGenericType && n.ContainingType == null && (n.Name == "Dictionary" || n.Name == "SortedDictionary" || n.Name == "IDictionary" || n.Name == "IReadOnlyDictionary") ? code + ".entrySet()" : code;
    }
    static string ToArray(string code, ITypeSymbol element)
    {
        var type = JavaType(element);
        if (Kind(element) == SpecialType.System_Byte || type == "short" || type == "byte") { _errors.Add("unsupported ToArray of " + element); return "null"; }
        if (type == "int" || type == "long" || type == "double" || type == "char" || type == "boolean" || type == "float") return "CsRuntime.CsLinq.to" + char.ToUpperInvariant(type[0]) + type.Substring(1) + "Array(" + code + ")";
        var open = type.IndexOf('<');
        return open < 0 ? "CsRuntime.CsLinq.toArray(" + code + ", " + type + "[]::new)" : "CsRuntime.CsLinq.toArray(" + code + ", n -> (" + type + "[]) new " + type.Substring(0, open) + "[n])";
    }
    static List<string> CollectionArguments(ArgumentListSyntax list, IMethodSymbol sym, SyntaxNode call)
        => sym != null && sym.Parameters.Length >= 1 && sym.Parameters[0].Type.ToDisplayString().StartsWith("System.Collections.Generic.IEnumerable<") && !_userTypes.Contains(sym.ContainingType) && list != null && list.Arguments.Count == 1
            ? new List<string> { "CsRuntime.CsLinq.toList(" + Sequence(list.Arguments[0].Expression) + ")" } : Arguments(list, sym, call);

    static readonly HashSet<string> Queries = new HashSet<string>
    {
        "where", "select", "selectMany", "groupBy", "toLookup", "toDictionary", "zip", "concat", "union", "intersect", "except", "orderBy", "orderByDescending", "thenBy", "thenByDescending",
        "distinct", "take", "skip", "takeWhile", "skipWhile", "toList", "toHashSet", "contains", "count", "any", "all", "elementAt", "aggregate", "reverse", "append", "prepend", "sequenceEqual", "minBy", "maxBy", "join", "groupJoin",
    };

    static string EmitQuery(InvocationExpressionSyntax inv, IMethodSymbol sym, ExpressionSyntax source, List<string> plain)
    {
        var name = char.ToLowerInvariant(sym.Name[0]) + sym.Name.Substring(1);
        var given = inv.ArgumentList.Arguments;
        var from = sym.ReducedFrom;
        if (from.Parameters.Any(p => p.Type.ToDisplayString().Contains("IEqualityComparer") || p.Type.ToDisplayString().Contains("IComparer") || p.Type.ToDisplayString().Contains("System.Range"))) return Refuse(inv, "query with a comparer or a range " + sym.Name);
        // Sequences among the arguments may be arrays; a selector of several must give lists.
        var args = given.Select((a, i) => sym.Parameters[i].Type.ToDisplayString().StartsWith("System.Collections.Generic.IEnumerable<") ? Sequence(a.Expression) : EmitExprForType(a.Expression, sym.Parameters[i].Type.TypeKind == TypeKind.Delegate ? null : sym.Parameters[i].Type)).ToList();
        var src = Sequence(source);
        string Call(string method, params string[] rest) => "CsRuntime.CsLinq." + method + "(" + string.Join(", ", new[] { src }.Concat(rest)) + ")";
        var takes = given.Count > 0 && sym.Parameters[0].Type is INamedTypeSymbol f && f.TypeKind == TypeKind.Delegate ? f.DelegateInvokeMethod.Parameters.Length : 0;
        switch (name)
        {
            case "select": if (takes == 2) return Call("selectIndexed", args[0]); break;
            case "where": case "selectMany": case "takeWhile": case "skipWhile":
                if (takes == 2 || given.Count > 1 && name != "selectMany") return Refuse(inv, "query " + sym.Name + " with an index or a result selector");
                if (name == "selectMany" && ((INamedTypeSymbol)sym.Parameters[0].Type).DelegateInvokeMethod.ReturnType is ITypeSymbol many && (many is IArrayTypeSymbol || Kind(many) == SpecialType.System_String))
                    return Refuse(inv, "query SelectMany over arrays; use ToList in the selector");
                if (given[0].Expression is LambdaExpressionSyntax flat && name == "selectMany" && flat.Body is ExpressionSyntax inner && _model.GetTypeInfo(inner).Type is ITypeSymbol made && (made is IArrayTypeSymbol || Kind(made) == SpecialType.System_String || made.Name.Contains("Dictionary")))
                    return Refuse(inv, "query SelectMany over arrays; use ToList in the selector");
                break;
            case "groupBy": if (given.Count > 2 || given.Count == 2 && ((INamedTypeSymbol)sym.Parameters[1].Type).DelegateInvokeMethod.Parameters.Length != 1) return Refuse(inv, "query GroupBy with a result selector"); break;
            case "toLookup": if (given.Count > 2 || given.Count == 2 && ((INamedTypeSymbol)sym.Parameters[1].Type).DelegateInvokeMethod?.Parameters.Length != 1) return Refuse(inv, "query ToLookup with a comparer"); break;
            case "aggregate": if (given.Count > 2) return Refuse(inv, "query Aggregate with a result selector"); break;
            case "toDictionary": if (given.Count == 1) args.Add("_x -> _x"); break;
            case "ofType": case "cast":
            {
                var to = sym.TypeArguments[0];
                var boxed = JavaType(to, true);
                if (to is INamedTypeSymbol g && g.IsGenericType || IsUnsignedSmall(Kind(to)) || Kind(to) == SpecialType.System_UInt64 || to is ITypeParameterSymbol || to is IArrayTypeSymbol || boxed.Contains("<")) return Refuse(inv, "query " + sym.Name + " of " + to);
                return Call(name, boxed + ".class");
            }
            case "toArray": return ToArray(src, ((IArrayTypeSymbol)sym.ReturnType).ElementType);
            case "defaultIfEmpty": return Call(name, given.Count > 0 ? args[0] : BoxedDefault(sym.TypeArguments[0]));
            case "first": case "last": case "single": case "firstOrDefault": case "lastOrDefault": case "singleOrDefault":
                if (takes == 1) src = Call("where", args[0]);
                var other = given.Count > takes ? args[takes] : BoxedDefault(sym.ReturnType);
                return name.EndsWith("OrDefault") ? Call(name, other) : Call(name);
            case "sum": case "min": case "max": case "average":
            {
                if (IsLifted(sym.ReturnType) || given.Count > 1 || given.Count == 1 && takes != 1) return Refuse(inv, "query " + sym.Name + " of nullable values");
                if (takes == 1) src = Call("select", args[0]);
                var kind = Kind(sym.ReturnType);
                if (name == "min" || name == "max") return IsUnsignedSmall(kind) || kind == SpecialType.System_UInt64 ? Refuse(inv, "query " + sym.Name + " of " + sym.ReturnType) : Call(name);
                if (name == "average") return kind == SpecialType.System_Double ? Call(name) : Refuse(inv, "query Average of " + sym.ReturnType);
                return kind == SpecialType.System_Int32 ? Call("sum") : kind == SpecialType.System_Int64 ? Call("sumLong") : kind == SpecialType.System_Double ? Call("sumDouble") : kind == SpecialType.System_Decimal ? Call("sumDecimal") : Refuse(inv, "query Sum of " + sym.ReturnType);
            }
        }
        return Queries.Contains(name) ? Call(name, args.ToArray()) : null;
    }
}
