using System;
using System.Collections.Generic;
using System.IO;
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
static class CSharpJavaTranslator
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
    static readonly HashSet<INamedTypeSymbol> _userTypes = new HashSet<INamedTypeSymbol>(SymbolEqualityComparer.Default);
    static readonly HashSet<INamedTypeSymbol> _structs = new HashSet<INamedTypeSymbol>(SymbolEqualityComparer.Default);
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
        sb.Append("  \"entry_class\": ").Append(entryClass == null ? "null" : Json(entryClass)).Append(",\n");
        sb.Append("  \"baseline_emitted\": ").Append(baselineEmitted ? "true" : "false").Append(",\n");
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
            }
            Directory.CreateDirectory(outDir);

            var parseOpts = CSharpParseOptions.Default.WithLanguageVersion(LanguageVersion.Latest);
            var trees = sources.Select(s => CSharpSyntaxTree.ParseText(File.ReadAllText(s, Encoding.UTF8), parseOpts, s)).ToArray();

            var hasMain = mainArg != null || trees.Any(t =>
                t.GetRoot().DescendantNodes().OfType<MethodDeclarationSyntax>().Any(m => m.Identifier.Text == "Main"));
            var compOpts = new CSharpCompilationOptions(
                hasMain ? OutputKind.ConsoleApplication : OutputKind.DynamicallyLinkedLibrary,
#if NETFRAMEWORK
                platform: Platform.X64,
#endif
                checkOverflow: false);
            var asmName = !string.IsNullOrEmpty(emitBaseline) ? Path.GetFileNameWithoutExtension(emitBaseline) : "migrated";
            var comp = CSharpCompilation.Create(asmName, trees, GetDefaultRefs(), compOpts);
            _comp = comp;

            var diags = comp.GetDiagnostics().Where(d => d.Severity == DiagnosticSeverity.Error).ToList();
            if (diags.Count > 0)
            {
                foreach (var d in diags.Take(40)) _errors.Add(d.ToString());
                WriteReport(outDir, "source_error", null, new List<string>(), 0, 0);
                return 2;
            }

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
                _model = comp.GetSemanticModel(tree);
                var root = tree.GetCompilationUnitRoot();
                foreach (var list in root.DescendantNodes().OfType<ArgumentListSyntax>())
                    CheckNamed(list, _model.GetSymbolInfo(list.Parent).Symbol as IMethodSymbol);
                foreach (var global in root.Members.OfType<GlobalStatementSyntax>().Take(1))
                    _errors.Add(global.GetLocation() + ": unsupported top-level statements; put them in a Main method");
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
                    var original = comp;
                    if (baselineSource != null)
                        original = comp.AddSyntaxTrees(CSharpSyntaxTree.ParseText(File.ReadAllText(baselineSource, Encoding.UTF8), parseOpts, baselineSource));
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

    static string SafeId(string name)
    {
        if (name.StartsWith("@")) name = name.Substring(1);
        return JavaKeywords.Contains(name) ? name + "_" : name;
    }

    // Java has no named arguments. In the declared order they are plain ones; in another order the values would be swapped.
    static void CheckNamed(ArgumentListSyntax list, IMethodSymbol sym)
    {
        if (list == null || sym == null) return;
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
            if (arr.Rank > 1) _errors.Add("unsupported array of " + arr.Rank + " dimensions: " + arr);
            if (arr.ElementType.SpecialType == SpecialType.System_Byte) return "byte[]";
            return JavaType(arr.ElementType) + "[]";
        }
        if (t is INamedTypeSymbol nt)
        {
            if (nt.OriginalDefinition.SpecialType == SpecialType.System_Nullable_T)
            {
                return JavaType(nt.TypeArguments[0], boxed: true);
            }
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
                full == "System.Collections.Generic.IEnumerable<T>" || full == "System.Collections.Generic.ICollection<T>")
                return "List<" + JavaType(nt.TypeArguments[0], boxed: true) + ">";
            if (full == "System.Collections.Generic.Dictionary<TKey, TValue>" || full == "System.Collections.Generic.IDictionary<TKey, TValue>")
                return "Map<" + JavaType(nt.TypeArguments[0], boxed: true) + ", " + JavaType(nt.TypeArguments[1], boxed: true) + ">";
            if (full == "System.Collections.Generic.HashSet<T>")
                return "Set<" + JavaType(nt.TypeArguments[0], boxed: true) + ">";
            if (full == "System.Collections.Generic.SortedDictionary<TKey, TValue>")
                return "Map<" + JavaType(nt.TypeArguments[0], boxed: true) + ", " + JavaType(nt.TypeArguments[1], boxed: true) + ">";
            if (full == "System.Collections.Generic.SortedSet<T>")
                return "Set<" + JavaType(nt.TypeArguments[0], boxed: true) + ">";
            if (full == "System.Text.RegularExpressions.Match") return "CsRuntime.CsMatch";
            if (full == "System.Text.RegularExpressions.Group") return "CsRuntime.CsGroup";
            if (full == "System.DateTime") return "CsRuntime.CsDateTime";
            if (full == "System.TimeSpan") return "CsRuntime.CsTimeSpan";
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
            if (full == "System.Exception") return "Exception";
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
            if (full.StartsWith("System.Predicate<")) return "Predicate<" + JavaType(nt.TypeArguments[0], true) + ">";
            if (nt.TypeArguments.Length > 0)
            {
                return SafeId(nt.Name) + "<" + string.Join(", ", nt.TypeArguments.Select(a => JavaType(a, true))) + ">";
            }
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
                if (t.TypeKind == TypeKind.Struct && t is INamedTypeSymbol ns && _structs.Contains(ns))
                    return "new " + SafeId(ns.Name) + "()";
                return "null";
        }
    }

    static string EmitType(BaseTypeDeclarationSyntax td, string ind, ref int methodCount, IMethodSymbol entry)
    {
        var sb = new StringBuilder();
        var sym = _model.GetDeclaredSymbol(td) as INamedTypeSymbol;
        var name = SafeId(td.Identifier.Text);

        if (td is EnumDeclarationSyntax ed)
        {
            sb.Append(ind).Append("public enum ").Append(name).Append(" {\n");
            var members = ed.Members.Select(m => SafeId(m.Identifier.Text)).ToList();
            sb.Append(ind).Append("    ").Append(string.Join(", ", members)).Append(";\n");
            sb.Append(ind).Append("}\n");
            return sb.ToString();
        }

        var isStruct = td is StructDeclarationSyntax;
        var isInterface = td is InterfaceDeclarationSyntax;
        var tdSyntax = (TypeDeclarationSyntax)td;
        var kw = isInterface ? "interface" : "class";
        var mods = ind + "public " + (ind.Length > 0 ? "static " : "") + kw + " " + name;

        if (tdSyntax.TypeParameterList != null)
        {
            mods += "<" + string.Join(", ", tdSyntax.TypeParameterList.Parameters.Select(p => SafeId(p.Identifier.Text))) + ">";
        }
        var ext = sym?.BaseType;
        if (!isInterface && !isStruct && ext != null && ext.SpecialType != SpecialType.System_Object && ext.SpecialType != SpecialType.System_ValueType)
        {
            mods += " extends " + JavaType(ext);
        }
        if (sym != null && sym.Interfaces.Length > 0)
        {
            var itfs = sym.Interfaces.Where(i => _userTypes.Contains(i.OriginalDefinition)).Select(i => JavaType(i)).ToList();
            if (itfs.Count > 0) mods += (isInterface ? " extends " : " implements ") + string.Join(", ", itfs);
        }
        sb.Append(mods).Append(" {\n");

        // Struct default constructor and .copy() helper for value semantics.
        var structFields = new List<Tuple<string, ITypeSymbol>>();

        foreach (var mem in tdSyntax.Members)
        {
            if (mem is FieldDeclarationSyntax fd)
            {
                var isStatic = fd.Modifiers.Any(m => m.IsKind(SyntaxKind.StaticKeyword) || m.IsKind(SyntaxKind.ConstKeyword));
                foreach (var v in fd.Declaration.Variables)
                {
                    var vs = _model.GetDeclaredSymbol(v) as IFieldSymbol;
                    var fty = JavaType(vs?.Type);
                    var fn = SafeId(v.Identifier.Text);
                    if (!isStatic && isStruct && vs != null) structFields.Add(Tuple.Create(fn, vs.Type));
                    var init = v.Initializer != null ? " = " + EmitExpr(v.Initializer.Value) : " = " + DefaultVal(vs?.Type);
                    sb.Append(ind).Append("    public ").Append(isStatic ? "static " : "").Append(fty).Append(" ").Append(fn).Append(init).Append(";\n");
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
                    sb.Append(ind).Append("    public ").Append(sfx).Append(pty).Append(" get_").Append(pn).Append("() { return ").Append(EmitExpr(pd.ExpressionBody.Expression)).Append("; }\n");
                }
                else if (pd.AccessorList != null)
                {
                    var getA = pd.AccessorList.Accessors.FirstOrDefault(a => a.IsKind(SyntaxKind.GetAccessorDeclaration));
                    var setA = pd.AccessorList.Accessors.FirstOrDefault(a => a.IsKind(SyntaxKind.SetAccessorDeclaration));
                    var auto = getA != null && getA.Body == null && getA.ExpressionBody == null;
                    if (auto)
                    {
                        var init = pd.Initializer != null ? " = " + EmitExpr(pd.Initializer.Value) : " = " + DefaultVal(ps?.Type);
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
                            sb.Append(getA.Body != null ? " {\n" + EmitBlockBody(getA.Body.Statements, ind + "        ") + ind + "    }\n" : " { return " + EmitExpr(getA.ExpressionBody.Expression) + "; }\n");
                        }
                        if (setA != null)
                        {
                            sb.Append(ind).Append("    public ").Append(sfx).Append("void set_").Append(pn).Append("(").Append(pty).Append(" value)");
                            sb.Append(setA.Body != null ? " {\n" + EmitBlockBody(setA.Body.Statements, ind + "        ") + ind + "    }\n" : " { " + EmitExpr(setA.ExpressionBody.Expression) + "; }\n");
                        }
                    }
                }
            }
            else if (mem is ConstructorDeclarationSyntax cd)
            {
                methodCount++;
                var parms = EmitParams(cd.ParameterList.Parameters);
                sb.Append(ind).Append("    public ").Append(name).Append("(").Append(string.Join(", ", parms)).Append(") {\n");
                if (cd.Initializer != null)
                {
                    var call = cd.Initializer.IsKind(SyntaxKind.BaseConstructorInitializer) ? "super" : "this";
                    sb.Append(ind).Append("        ").Append(call).Append("(").Append(string.Join(", ", cd.Initializer.ArgumentList.Arguments.Select(a => EmitExpr(a.Expression)))).Append(");\n");
                }
                if (cd.Body != null) sb.Append(EmitBlockBody(cd.Body.Statements, ind + "        "));
                sb.Append(ind).Append("    }\n");
            }
            else if (mem is MethodDeclarationSyntax md)
            {
                methodCount++;
                var ms = _model.GetDeclaredSymbol(md);
                var isEntryMethod = entry != null && SymbolEqualityComparer.Default.Equals(entry, ms);
                var isStatic = md.Modifiers.Any(m => m.IsKind(SyntaxKind.StaticKeyword));
                var isAbstract = md.Modifiers.Any(m => m.IsKind(SyntaxKind.AbstractKeyword));
                var ret = isEntryMethod ? "void" : JavaType(ms?.ReturnType);
                var mname = isEntryMethod ? "main" : SafeId(md.Identifier.Text);
                var tps = md.TypeParameterList != null ? "<" + string.Join(", ", md.TypeParameterList.Parameters.Select(p => SafeId(p.Identifier.Text))) + "> " : "";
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
                    sb.Append(hdr).Append(" { ");
                    if (ms != null && ms.ReturnsVoid) sb.Append(EmitExpr(md.ExpressionBody.Expression)).Append("; }\n");
                    else sb.Append("return ").Append(EmitExpr(md.ExpressionBody.Expression)).Append("; }\n");
                }
                else
                {
                    var prevRefs = new List<ILocalSymbol>(_refOutLocals);
                    _refOutLocals.Clear();
                    if (md.Body != null)
                    {
                        foreach (var arg in md.Body.DescendantNodes().OfType<ArgumentSyntax>())
                        {
                            if (arg.RefKindKeyword.IsKind(SyntaxKind.RefKeyword) || arg.RefKindKeyword.IsKind(SyntaxKind.OutKeyword))
                            {
                                var asym = _model.GetSymbolInfo(arg.Expression).Symbol as ILocalSymbol;
                                if (asym != null) _refOutLocals.Add(asym);
                            }
                        }
                    }
                    sb.Append(hdr).Append(" {\n");
                    if (md.Body != null) sb.Append(EmitBlockBody(md.Body.Statements, ind + "        "));
                    sb.Append(ind).Append("    }\n");
                    _refOutLocals.Clear();
                    foreach (var pr in prevRefs) _refOutLocals.Add(pr);
                }
            }
            else if (mem is BaseTypeDeclarationSyntax nested)
            {
                sb.Append(EmitType(nested, ind + "    ", ref methodCount, entry));
            }
        }

        if (isStruct)
        {
            var hasDefaultCtor = tdSyntax.Members.OfType<ConstructorDeclarationSyntax>().Any(c => c.ParameterList.Parameters.Count == 0);
            if (!hasDefaultCtor) sb.Append(ind).Append("    public ").Append(name).Append("() {}\n");
            sb.Append(ind).Append("    public ").Append(name).Append(" copy() {\n");
            sb.Append(ind).Append("        ").Append(name).Append(" _c = new ").Append(name).Append("();\n");
            foreach (var sf in structFields)
            {
                var expr = _structs.Contains(sf.Item2) ? "this." + sf.Item1 + ".copy()" : "this." + sf.Item1;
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
            outList.Add(ty + " " + SafeId(p.Identifier.Text));
        }
        return outList;
    }

    static string EmitBlockBody(SyntaxList<StatementSyntax> stmts, string ind)
    {
        var sb = new StringBuilder();
        foreach (var s in stmts) sb.Append(EmitStmt(s, ind));
        return sb.ToString();
    }

    static string EmitStmt(StatementSyntax st, string ind)
    {
        if (st is EmptyStatementSyntax) return ind + ";\n";
        if (st is CheckedStatementSyntax plain && plain.IsKind(SyntaxKind.UncheckedStatement)) return EmitStmt(plain.Block, ind);   // Java never checks
        if (st is BlockSyntax b) return ind + "{\n" + EmitBlockBody(b.Statements, ind + "    ") + ind + "}\n";
        if (st is LocalDeclarationStatementSyntax ld)
        {
            var sb = new StringBuilder();
            var tInfo = _model.GetTypeInfo(ld.Declaration.Type);
            var isStructLocal = tInfo.Type != null && _structs.Contains(tInfo.Type);
            var ty = JavaType(tInfo.Type);
            foreach (var v in ld.Declaration.Variables)
            {
                var nm = SafeId(v.Identifier.Text);
                var lsym = _model.GetDeclaredSymbol(v) as ILocalSymbol;
                var init = v.Initializer != null ? EmitExpr(v.Initializer.Value) : DefaultVal(tInfo.Type);
                if (isStructLocal && v.Initializer != null && !(v.Initializer.Value is ObjectCreationExpressionSyntax) && !(v.Initializer.Value is DefaultExpressionSyntax))
                    init = init + ".copy()";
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
        if (st is ExpressionStatementSyntax es) return ind + EmitExpr(es.Expression) + ";\n";
        if (st is ReturnStatementSyntax rs) return rs.Expression == null ? ind + "return;\n" : ind + "return " + EmitExpr(rs.Expression) + ";\n";
        if (st is IfStatementSyntax ifs)
        {
            var sb = new StringBuilder();
            sb.Append(ind).Append("if (").Append(EmitExpr(ifs.Condition)).Append(") ");
            sb.Append(ifs.Statement is BlockSyntax ib ? "{\n" + EmitBlockBody(ib.Statements, ind + "    ") + ind + "}\n" : "\n" + EmitStmt(ifs.Statement, ind + "    "));
            if (ifs.Else != null)
            {
                if (ifs.Else.Statement is IfStatementSyntax) sb.Append(ind).Append("else ").Append(EmitStmt(ifs.Else.Statement, ind).TrimStart());
                else sb.Append(ind).Append("else {\n").Append(ifs.Else.Statement is BlockSyntax eb ? EmitBlockBody(eb.Statements, ind + "    ") : EmitStmt(ifs.Else.Statement, ind + "    ")).Append(ind).Append("}\n");
            }
            return sb.ToString();
        }
        if (st is WhileStatementSyntax ws)
            return ind + "while (" + EmitExpr(ws.Condition) + ") {\n" + EmitStmtBody(ws.Statement, ind + "    ") + ind + "}\n";
        if (st is DoStatementSyntax ds)
            return ind + "do {\n" + EmitStmtBody(ds.Statement, ind + "    ") + ind + "} while (" + EmitExpr(ds.Condition) + ");\n";
        if (st is ForStatementSyntax fs)
        {
            var init = fs.Declaration != null
                ? EmitForDecl(fs.Declaration)
                : string.Join(", ", fs.Initializers.Select(EmitExpr));
            var cond = fs.Condition != null ? EmitExpr(fs.Condition) : "";
            var inc = string.Join(", ", fs.Incrementors.Select(EmitExpr));
            return ind + "for (" + init + "; " + cond + "; " + inc + ") {\n" + EmitStmtBody(fs.Statement, ind + "    ") + ind + "}\n";
        }
        if (st is ForEachStatementSyntax fe)
        {
            var sym = _model.GetDeclaredSymbol(fe);
            var exprType = _model.GetTypeInfo(fe.Expression).Type;
            var iter = EmitExpr(fe.Expression);
            if (exprType is INamedTypeSymbol pairs && pairs.ContainingType == null && pairs.ContainingNamespace?.ToDisplayString() == "System.Collections.Generic" && (pairs.Name == "Dictionary" || pairs.Name == "SortedDictionary"))
                iter = iter + ".entrySet()";
            if (exprType != null && exprType.SpecialType == SpecialType.System_String)
                iter = iter + ".toCharArray()";
            if (exprType is IArrayTypeSymbol bytes && bytes.ElementType.SpecialType == SpecialType.System_Byte)
            {
                var raw = "_b" + (++_tmp);   // a Java byte is signed
                return ind + "for (byte " + raw + " : " + iter + ") {\n" + ind + "    " + JavaType(sym?.Type) + " " + SafeId(fe.Identifier.Text) + " = " + raw + " & 0xFF;\n" + EmitStmtBody(fe.Statement, ind + "    ") + ind + "}\n";
            }
            return ind + "for (" + JavaType(sym?.Type) + " " + SafeId(fe.Identifier.Text) + " : " + iter + ") {\n" + EmitStmtBody(fe.Statement, ind + "    ") + ind + "}\n";
        }
        if (st is SwitchStatementSyntax sw)
        {
            var sb = new StringBuilder();
            sb.Append(ind).Append("switch (").Append(EmitExpr(sw.Expression)).Append(") {\n");
            foreach (var sec in sw.Sections)
            {
                foreach (var lbl in sec.Labels)
                {
                    if (lbl is CaseSwitchLabelSyntax cl) sb.Append(ind).Append("    case ").Append(EmitExpr(cl.Value)).Append(":\n");
                    else if (lbl is DefaultSwitchLabelSyntax) sb.Append(ind).Append("    default:\n");
                    else _errors.Add(lbl.GetLocation() + ": unsupported case label " + lbl);
                }
                sb.Append(EmitBlockBody(sec.Statements, ind + "        "));
            }
            sb.Append(ind).Append("}\n");
            return sb.ToString();
        }
        if (st is BreakStatementSyntax) return ind + "break;\n";
        if (st is ContinueStatementSyntax) return ind + "continue;\n";
        if (st is ThrowStatementSyntax ts) return ind + "throw " + EmitExpr(ts.Expression) + ";\n";
        if (st is TryStatementSyntax tr)
        {
            var sb = new StringBuilder();
            sb.Append(ind).Append("try {\n").Append(EmitBlockBody(tr.Block.Statements, ind + "    ")).Append(ind).Append("}\n");
            foreach (var c in tr.Catches)
            {
                var cty = c.Declaration != null ? JavaType(_model.GetTypeInfo(c.Declaration.Type).Type) : "Exception";
                var cname = c.Declaration != null && c.Declaration.Identifier.Text != "" ? SafeId(c.Declaration.Identifier.Text) : "_e" + (++_tmp);
                sb.Append(ind).Append("catch (").Append(cty).Append(" ").Append(cname).Append(") {\n").Append(EmitBlockBody(c.Block.Statements, ind + "    ")).Append(ind).Append("}\n");
            }
            if (tr.Finally != null) sb.Append(ind).Append("finally {\n").Append(EmitBlockBody(tr.Finally.Block.Statements, ind + "    ")).Append(ind).Append("}\n");
            return sb.ToString();
        }
        if (st is UsingStatementSyntax us)
        {
            var sb = new StringBuilder();
            sb.Append(ind).Append("{\n");
            var dispVar = "_u" + (++_tmp);
            if (us.Declaration != null)
            {
                var tInfo = _model.GetTypeInfo(us.Declaration.Type);
                var ty = JavaType(tInfo.Type);
                foreach (var v in us.Declaration.Variables)
                {
                    var nm = SafeId(v.Identifier.Text);
                    var init = v.Initializer != null ? EmitExpr(v.Initializer.Value) : DefaultVal(tInfo.Type);
                    sb.Append(ind).Append("    ").Append(ty).Append(" ").Append(nm).Append(" = ").Append(init).Append(";\n");
                    dispVar = nm;
                }
            }
            else if (us.Expression != null)
            {
                var ty = JavaType(_model.GetTypeInfo(us.Expression).Type);
                sb.Append(ind).Append("    ").Append(ty).Append(" ").Append(dispVar).Append(" = ").Append(EmitExpr(us.Expression)).Append(";\n");
            }
            sb.Append(ind).Append("    try {\n");
            sb.Append(EmitStmtBody(us.Statement, ind + "        "));
            sb.Append(ind).Append("    } finally {\n");
            sb.Append(ind).Append("        if (").Append(dispVar).Append(" != null) ").Append(dispVar).Append(".Dispose();\n");
            sb.Append(ind).Append("    }\n");
            sb.Append(ind).Append("}\n");
            return sb.ToString();
        }
        _errors.Add(st.GetLocation().ToString() + ": unsupported statement " + st.Kind());
        return ind + "\n";
    }

    static string EmitForDecl(VariableDeclarationSyntax decl)
    {
        var ty = JavaType(_model.GetTypeInfo(decl.Type).Type);
        return ty + " " + string.Join(", ", decl.Variables.Select(v =>
            SafeId(v.Identifier.Text) + (v.Initializer != null ? " = " + EmitExpr(v.Initializer.Value) : "")));
    }

    static string EmitStmtBody(StatementSyntax st, string ind)
        => st is BlockSyntax b ? EmitBlockBody(b.Statements, ind) : EmitStmt(st, ind);

    // A branch of ?: in the type of the whole. An int next to a boxed Long would not compile, and two numbers would mix.
    static string EmitArm(ExpressionSyntax arm)
    {
        var info = _model.GetTypeInfo(arm);
        var code = EmitExpr(arm);
        var to = Kind(info.ConvertedType);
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
        if (to == SpecialType.System_UInt64 && fractional) _errors.Add(cast.GetLocation() + ": unsupported conversion of a floating-point number to ulong");
        if (from == SpecialType.System_UInt64 && (to == SpecialType.System_Double || to == SpecialType.System_Single))
            return "CsRuntime.unsigned(" + code + ")." + (to == SpecialType.System_Double ? "double" : "float") + "Value()";
        if (IsUnsignedSmall(to) && (IsWhole(from) || fractional)) return Fit(to, fractional ? "(long)(" + code + ")" : code);
        return "(" + JavaType(_model.GetTypeInfo(cast.Type).Type) + ")(" + code + ")";
    }

    // ``target op= value`` and ``target++`` where Java's own operator computes something else. Null where Java's is right.
    static string EmitUpdate(ExpressionSyntax whole, ExpressionSyntax target, string op, string value, SpecialType valueType, bool postfix)
    {
        while (target is ParenthesizedExpressionSyntax inner) target = inner.Expression;
        var type = _model.GetTypeInfo(target).Type;
        var kind = Kind(type);
        var property = _model.GetSymbolInfo(target).Symbol as IPropertySymbol;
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
        if (!repeatable || !known || property != null && used)
        {
            _errors.Add(whole.GetLocation() + ": unsupported update " + whole);
            return "null";
        }
        var old = EmitExpr(target);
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
            return (property.IsStatic ? SafeId(property.ContainingType.Name) : receiver == null ? "this" : EmitExpr(receiver)) + ".set_" + SafeId(property.Name) + "(" + result + ")";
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
        if (e is TypeOfExpressionSyntax tof) return JavaType(_model.GetTypeInfo(tof.Type).Type) + ".class";
        if (e is CheckedExpressionSyntax chk)
        {
            if (chk.IsKind(SyntaxKind.CheckedExpression)) _errors.Add(chk.GetLocation() + ": unsupported checked expression " + chk);
            return "(" + EmitExpr(chk.Expression) + ")";
        }
        if (e is PrefixUnaryExpressionSyntax pre)
        {
            var ptInfo = _model.GetTypeInfo(pre.Operand).Type;
            if (pre.OperatorToken.IsKind(SyntaxKind.MinusToken) && ptInfo?.SpecialType == SpecialType.System_Decimal)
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
        if (e is PostfixUnaryExpressionSyntax post)
        {
            if (post.OperatorToken.IsKind(SyntaxKind.ExclamationToken)) return EmitExpr(post.Operand);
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
        if (e is ImplicitArrayCreationExpressionSyntax iac) return "new " + JavaType(_model.GetTypeInfo(iac).Type) + " { " + string.Join(", ", iac.Initializer.Expressions.Select(EmitExpr)) + " }";
        if (e is InitializerExpressionSyntax init && init.IsKind(SyntaxKind.ArrayInitializerExpression))
        {
            var initTy = _model.GetTypeInfo(init).ConvertedType ?? _model.GetTypeInfo(init).Type;
            if (initTy is IArrayTypeSymbol)
                return "new " + JavaType(initTy) + " { " + string.Join(", ", init.Expressions.Select(EmitExpr)) + " }";
            return "{ " + string.Join(", ", init.Expressions.Select(EmitExpr)) + " }";
        }
        if (e is SimpleLambdaExpressionSyntax sl)
            return "(" + SafeId(sl.Parameter.Identifier.Text) + " -> " + EmitLambdaBody(sl.Body) + ")";
        if (e is ParenthesizedLambdaExpressionSyntax pl)
            return "((" + string.Join(", ", pl.ParameterList.Parameters.Select(p => SafeId(p.Identifier.Text))) + ") -> " + EmitLambdaBody(pl.Body) + ")";
        if (e is SwitchExpressionSyntax sx) return EmitSwitchExpr(sx);
        if (e is ConditionalAccessExpressionSyntax ca)
        {
            var caVar = "_ca" + (++_tmp);
            var prev = _caVar;
            _caVar = caVar;
            var body = EmitExpr(ca.WhenNotNull);
            _caVar = prev;
            return "CsRuntime.nullCond(" + EmitExpr(ca.Expression) + ", " + caVar + " -> " + body + ")";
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
        if (e is IsPatternExpressionSyntax ip && ip.Pattern is DeclarationPatternSyntax dp)
            return EmitExpr(ip.Expression) + " instanceof " + JavaType(_model.GetTypeInfo(dp.Type).Type) + " " + SafeId(dp.Designation.ToString());
        if (e is IsPatternExpressionSyntax ip2 && ip2.Pattern is ConstantPatternSyntax cp)
            return "Objects.equals(" + EmitExpr(ip2.Expression) + ", " + EmitExpr(cp.Expression) + ")";
        if (e is DeclarationExpressionSyntax de) return SafeId(de.Designation.ToString());
        _errors.Add(e.GetLocation().ToString() + ": unsupported expression " + e.Kind());
        return "null";
    }

    static string EmitLambdaBody(CSharpSyntaxNode body)
        => body is BlockSyntax b ? "{\n" + EmitBlockBody(b.Statements, "            ") + "        }" : EmitExpr((ExpressionSyntax)body);

    static string EmitLiteral(LiteralExpressionSyntax lit)
    {
        if (lit.IsKind(SyntaxKind.NullLiteralExpression)) return "null";
        if (lit.IsKind(SyntaxKind.TrueLiteralExpression)) return "true";
        if (lit.IsKind(SyntaxKind.FalseLiteralExpression)) return "false";
        if (lit.IsKind(SyntaxKind.StringLiteralExpression)) return Json((string)lit.Token.Value);
        if (lit.IsKind(SyntaxKind.CharacterLiteralExpression)) return lit.Token.Text;
        if (lit.IsKind(SyntaxKind.DefaultLiteralExpression)) return DefaultVal(_model.GetTypeInfo(lit).ConvertedType);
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
            if (part is InterpolatedStringTextSyntax txt) fmt.Append(txt.TextToken.ValueText.Replace("{", "{{").Replace("}", "}}"));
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
        if (sym is IParameterSymbol ps && (ps.RefKind == RefKind.Ref || ps.RefKind == RefKind.Out))
        {
            return SafeId(id.Identifier.Text) + ".value";
        }
        if (sym is ILocalSymbol ls && _refOutLocals.Contains(ls))
        {
            return SafeId(id.Identifier.Text) + ".value";
        }
        return SafeId(id.Identifier.Text);
    }

    static string EmitBinary(BinaryExpressionSyntax bin)
    {
        var op = bin.OperatorToken.Text;
        var lt = _model.GetTypeInfo(bin.Left).Type;
        var rt = _model.GetTypeInfo(bin.Right).Type;
        if (bin.IsKind(SyntaxKind.CoalesceExpression))
        {
            var l = EmitExpr(bin.Left);
            return "(" + l + " != null ? " + l + " : " + EmitExpr(bin.Right) + ")";
        }
        if (bin.IsKind(SyntaxKind.AsExpression))
            return "((" + EmitExpr(bin.Left) + " instanceof " + JavaType(_model.GetTypeInfo(bin.Right).Type) + ") ? (" + JavaType(_model.GetTypeInfo(bin.Right).Type) + ") " + EmitExpr(bin.Left) + " : null)";
        if (bin.IsKind(SyntaxKind.IsExpression))
            return "(" + EmitExpr(bin.Left) + " instanceof " + JavaType(_model.GetTypeInfo(bin.Right).Type) + ")";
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
        var rhs = EmitExpr(asg.Right);
        if (asg.IsKind(SyntaxKind.CoalesceAssignmentExpression))
        {
            _errors.Add(asg.GetLocation() + ": unsupported assignment " + asg);
            return "null";
        }
        if (!asg.IsKind(SyntaxKind.SimpleAssignmentExpression))
        {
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
            return target + ".set_" + SafeId(iprop.Name) + "(" + rhs + ")";
        }
        if (asg.Left is MemberAccessExpressionSyntax ma && lSym is IPropertySymbol prop && _userTypes.Contains(prop.ContainingType))
        {
            var target = prop.IsStatic ? SafeId(prop.ContainingType.Name) : EmitExpr(ma.Expression);
            return target + ".set_" + SafeId(prop.Name) + "(" + rhs + ")";
        }
        if (asg.Left is ElementAccessExpressionSyntax ea)
        {
            var ty = _model.GetTypeInfo(ea.Expression).Type as INamedTypeSymbol;
            var full = ty?.ConstructedFrom.ToDisplayString() ?? "";
            var isDict = full == "System.Collections.Generic.Dictionary<TKey, TValue>" || full == "System.Collections.Generic.SortedDictionary<TKey, TValue>";
            var isList = full == "System.Collections.Generic.List<T>" || full == "System.Collections.Generic.IList<T>";
            if ((isDict || isList) && !asg.IsKind(SyntaxKind.SimpleAssignmentExpression))
                return EmitCompoundElementAssign(asg, ea, ty.TypeArguments[isDict ? 1 : 0], isDict);
            if (isDict)
                return EmitExpr(ea.Expression) + ".put(" + EmitExprForType(ea.ArgumentList.Arguments[0].Expression, ty.TypeArguments[0]) + ", " + EmitExprForType(asg.Right, ty.TypeArguments[1]) + ")";
            if (isList)
                return EmitExpr(ea.Expression) + ".set(" + EmitExpr(ea.ArgumentList.Arguments[0].Expression) + ", " + EmitExprForType(asg.Right, ty.TypeArguments[0]) + ")";
        }
        var lhsTy = _model.GetTypeInfo(asg.Left).Type;
        if (lhsTy != null && _structs.Contains(lhsTy) &&
            !(asg.Right is ObjectCreationExpressionSyntax) &&
            !(asg.Right is ImplicitObjectCreationExpressionSyntax) &&
            !(asg.Right is DefaultExpressionSyntax) &&
            !(asg.Right is InvocationExpressionSyntax))
        {
            rhs = rhs + ".copy()";
        }
        return EmitExpr(asg.Left) + " " + asg.OperatorToken.Text + " " + rhs;
    }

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
        return recv + (isDict ? ".put(" : ".set(") + key + ", " + value + ")";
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
            return SafeId(fs.ContainingType.Name) + "." + SafeId(nm);
        }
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
        if (nm == "Length" && _model.GetTypeInfo(ma.Expression).Type is IArrayTypeSymbol) return obj + ".length";
        if (nm == "Count" && (ownerName.StartsWith("System.Collections.Generic."))) return obj + ".size()";
        if (nm == "Key" && ownerName.StartsWith("System.Collections.Generic.KeyValuePair<")) return obj + ".getKey()";
        if (nm == "Value" && ownerName.StartsWith("System.Collections.Generic.KeyValuePair<")) return obj + ".getValue()";
        if (nm == "Keys" && ownerName.StartsWith("System.Collections.Generic.Dictionary<")) return obj + ".keySet()";
        if (nm == "Values" && ownerName.StartsWith("System.Collections.Generic.Dictionary<")) return obj + ".values()";
        if (sym is IPropertySymbol up && up.ContainingType != null && _userTypes.Contains(up.ContainingType))
            return (up.IsStatic ? SafeId(up.ContainingType.Name) : obj) + ".get_" + SafeId(nm) + "()";
        if (ownerName == "System.Text.StringBuilder" && nm == "Length") return obj + ".length()";
        if (ownerName == "System.Exception" && nm == "Message") return obj + ".getMessage()";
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
        var idx = EmitExpr(ea.ArgumentList.Arguments[0].Expression);
        if (ty?.SpecialType == SpecialType.System_String) return obj + ".charAt(" + idx + ")";
        if (ty != null && ty.ToDisplayString().StartsWith("System.Collections.Generic.List<")) return obj + ".get(" + idx + ")";
        if (ty != null && ty.ToDisplayString().StartsWith("System.Collections.Generic.Dictionary<")) return "CsRuntime.dictGet(" + obj + ", " + idx + ")";
        if (ty != null && ty.ToDisplayString().StartsWith("System.Collections.Generic.SortedDictionary<")) return "CsRuntime.dictGet(" + obj + ", " + idx + ")";
        if (ea.Expression is MemberAccessExpressionSyntax gma && gma.Name.Identifier.Text == "Groups")
            return EmitExpr(gma.Expression) + ".groupAt(" + idx + ")";
        return (ty as IArrayTypeSymbol)?.ElementType.SpecialType == SpecialType.System_Byte ? "(" + obj + "[" + idx + "] & 0xFF)" : obj + "[" + idx + "]";
    }

    static string EmitInvocation(InvocationExpressionSyntax inv)
    {
        var sym = _model.GetSymbolInfo(inv).Symbol as IMethodSymbol;
        var args = inv.ArgumentList.Arguments.Select(a =>
        {
            if (a.RefKindKeyword.IsKind(SyntaxKind.RefKeyword) || a.RefKindKeyword.IsKind(SyntaxKind.OutKeyword))
            {
                if (a.Expression is IdentifierNameSyntax rid)
                {
                    var rs = _model.GetSymbolInfo(rid).Symbol;
                    if (rs is ILocalSymbol rls && _refOutLocals.Contains(rls))
                        return SafeId(rid.Identifier.Text);
                    if (rs is IParameterSymbol rps && (rps.RefKind == RefKind.Ref || rps.RefKind == RefKind.Out))
                        return SafeId(rid.Identifier.Text);
                }
                return EmitExpr(a.Expression);
            }
            var emitted = EmitExpr(a.Expression);
            var aty = _model.GetTypeInfo(a.Expression).Type;
            if (aty != null && _structs.Contains(aty) &&
                !(a.Expression is ObjectCreationExpressionSyntax) &&
                !(a.Expression is ImplicitObjectCreationExpressionSyntax) &&
                !(a.Expression is DefaultExpressionSyntax) &&
                !(a.Expression is InvocationExpressionSyntax))
            {
                return emitted + ".copy()";
            }
            return emitted;
        }).ToList();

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
            if (extOwner == "System.Linq.Enumerable")
            {
                var linqName = char.ToLowerInvariant(sym.Name[0]) + sym.Name.Substring(1);
                var allArgs = new List<string> { recv };
                allArgs.AddRange(args);
                if (new[] { "where", "select", "selectMany", "groupBy", "toDictionary", "zip", "concat",
                    "union", "intersect", "except", "orderBy", "orderByDescending", "distinct", "take", "skip",
                    "takeWhile", "skipWhile", "toList", "toHashSet", "contains", "defaultIfEmpty",
                    "count", "any", "all", "first", "firstOrDefault",
                    "last", "lastOrDefault", "single", "singleOrDefault", "elementAt", "average",
                    "aggregate", "sum", "min", "max", "reverse" }.Contains(linqName))
                {
                    return "CsRuntime.CsLinq." + linqName + "(" + string.Join(", ", allArgs) + ")";
                }
            }
            if (_userTypes.Contains(sym.ContainingType))
            {
                var allArgs = new List<string> { recv };
                allArgs.AddRange(args);
                return SafeId(sym.ContainingType.Name) + "." + SafeId(sym.Name) + "(" + string.Join(", ", allArgs) + ")";
            }
        }

        var owner = sym.ContainingType?.ToDisplayString() ?? "";
        var mn = sym.Name;

        // User method call
        if (sym.ContainingType != null && _userTypes.Contains(sym.ContainingType))
        {
            if (inv.Expression is MemberAccessExpressionSyntax uma)
                return (sym.IsStatic ? SafeId(sym.ContainingType.Name) : EmitExpr(uma.Expression)) + "." + SafeId(mn) + "(" + string.Join(", ", args) + ")";
            if (inv.Expression is MemberBindingExpressionSyntax)
                return _caVar + "." + SafeId(mn) + "(" + string.Join(", ", args) + ")";
            return SafeId(mn) + "(" + string.Join(", ", args) + ")";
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
                case "Substring": return args.Count == 1 ? recvExpr + ".substring(" + args[0] + ")" : "CsRuntime.strSubstring(" + recvExpr + ", " + args[0] + ", " + args[1] + ")";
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
                case "Contains": return recvExpr + (sym.Parameters[0].Type.SpecialType == SpecialType.System_Char ? ".indexOf(" + args[0] + ") >= 0" : ".contains(" + args[0] + ")");
                case "StartsWith" when args.Count == 1 && sym.Parameters[0].Type.SpecialType == SpecialType.System_String: return recvExpr + ".startsWith(" + args[0] + ")";
                case "EndsWith" when args.Count == 1 && sym.Parameters[0].Type.SpecialType == SpecialType.System_String: return recvExpr + ".endsWith(" + args[0] + ")";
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
            if (mn == "GetNames") return "CsRuntime.CsEnum.getNames(" + args[0] + ")";
        }
        if (owner == "System.Text.StringBuilder")
        {
            if (mn == "Append" && args.Count == 1) return recvExpr + ".append(" + AppendText(sym.Parameters[0].Type, args[0]) + ")";
            if (mn == "Append" && args.Count == 2 && sym.Parameters[0].Type.SpecialType == SpecialType.System_Char) return recvExpr + ".append(String.valueOf(" + args[0] + ").repeat(" + args[1] + "))";
            if (mn == "Append" && args.Count == 3 && sym.Parameters[0].Type.SpecialType == SpecialType.System_String) return recvExpr + ".append(CsRuntime.strSubstring(" + string.Join(", ", args) + "))";
            if (mn == "AppendLine" && args.Count <= 1) return recvExpr + (args.Count > 0 ? ".append(CsRuntime.str(" + args[0] + "))" : "") + ".append(\"\\n\")";
            if (mn == "ToString") return recvExpr + ".toString()";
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
        if (owner.StartsWith("System.Collections.Generic.SortedDictionary<"))
        {
            var keyTy = sym.ContainingType.TypeArguments.Length > 0 ? sym.ContainingType.TypeArguments[0] : null;
            var valTy = sym.ContainingType.TypeArguments.Length > 1 ? sym.ContainingType.TypeArguments[1] : null;
            var argExprs = inv.ArgumentList.Arguments;
            if (mn == "Add") return "CsRuntime.dictAdd(" + recvExpr + ", " + EmitExprForType(argExprs[0].Expression, keyTy) + ", " + EmitExprForType(argExprs[1].Expression, valTy) + ")";
            if (mn == "ContainsKey") return recvExpr + ".containsKey(" + EmitExprForType(argExprs[0].Expression, keyTy) + ")";
            if (mn == "Remove") return recvExpr + ".remove(" + EmitExprForType(argExprs[0].Expression, keyTy) + ")";
        }
        if (owner.StartsWith("System.Collections.Generic.List<") || owner.StartsWith("System.Collections.Generic.IList<"))
        {
            var elemTy = sym.ContainingType.TypeArguments.Length > 0 ? sym.ContainingType.TypeArguments[0] : null;
            var argExprs = inv.ArgumentList.Arguments;
            if (mn == "Add") return recvExpr + ".add(" + EmitExprForType(argExprs[0].Expression, elemTy) + ")";
            if (mn == "AddRange") return "CsRuntime.listAddRange(" + recvExpr + ", " + args[0] + ")";
            if (mn == "Insert") return recvExpr + ".add(" + args[0] + ", " + EmitExprForType(argExprs[1].Expression, elemTy) + ")";
            if (mn == "IndexOf") return recvExpr + ".indexOf(" + EmitExprForType(argExprs[0].Expression, elemTy) + ")";
            if (mn == "Remove") return recvExpr + ".remove((Object)(" + EmitExprForType(argExprs[0].Expression, elemTy) + "))";
            if (mn == "RemoveAt") return "CsRuntime.listRemoveAt(" + recvExpr + ", " + args[0] + ")";
            if (mn == "Contains") return recvExpr + ".contains(" + EmitExprForType(argExprs[0].Expression, elemTy) + ")";
            if (mn == "Clear") return recvExpr + ".clear()";
            if (mn == "Sort" && args.Count == 0) return recvExpr + ".sort(CsRuntime.defaultOrder())";
            if (mn == "Sort" && args.Count == 1 && sym.Parameters[0].Type.TypeKind == TypeKind.Delegate) return recvExpr + ".sort((" + args[0] + ")::apply)";
            if (mn == "Reverse") return "Collections.reverse(" + recvExpr + ")";
        }
        if (owner.StartsWith("System.Collections.Generic.Dictionary<"))
        {
            var keyTy = sym.ContainingType.TypeArguments.Length > 0 ? sym.ContainingType.TypeArguments[0] : null;
            var valTy = sym.ContainingType.TypeArguments.Length > 1 ? sym.ContainingType.TypeArguments[1] : null;
            var argExprs = inv.ArgumentList.Arguments;
            if (mn == "Add") return "CsRuntime.dictAdd(" + recvExpr + ", " + EmitExprForType(argExprs[0].Expression, keyTy) + ", " + EmitExprForType(argExprs[1].Expression, valTy) + ")";
            if (mn == "TryGetValue") return "CsRuntime.dictTryGetValue(" + recvExpr + ", " + EmitExprForType(argExprs[0].Expression, keyTy) + ", " + args[1] + ")";
            if (mn == "ContainsKey") return recvExpr + ".containsKey(" + EmitExprForType(argExprs[0].Expression, keyTy) + ")";
            if (mn == "Remove") return recvExpr + ".remove(" + EmitExprForType(argExprs[0].Expression, keyTy) + ")";
            if (mn == "Clear") return recvExpr + ".clear()";
        }
        if (owner.StartsWith("System.Collections.Generic.HashSet<"))
        {
            if (mn == "Add") return recvExpr + ".add(" + args[0] + ")";
            if (mn == "Contains") return recvExpr + ".contains(" + args[0] + ")";
            if (mn == "Remove") return recvExpr + ".remove(" + args[0] + ")";
            if (mn == "UnionWith") return "CsRuntime.setUnionWith(" + recvExpr + ", " + args[0] + ")";
            if (mn == "IntersectWith") return "CsRuntime.setIntersectWith(" + recvExpr + ", " + args[0] + ")";
            if (mn == "ExceptWith") return "CsRuntime.setExceptWith(" + recvExpr + ", " + args[0] + ")";
        }
        if (owner.StartsWith("System.Collections.Generic.Queue<"))
        {
            if (mn == "Enqueue") return recvExpr + ".addLast(" + args[0] + ")";
            if (mn == "Dequeue") return recvExpr + ".removeFirst()";
            if (mn == "Peek") return recvExpr + ".peekFirst()";
        }
        if (owner.StartsWith("System.Collections.Generic.Stack<"))
        {
            if (mn == "Push") return recvExpr + ".push(" + args[0] + ")";
            if (mn == "Pop") return recvExpr + ".pop()";
            if (mn == "Peek") return recvExpr + ".peek()";
        }
        if (owner == "System.Array")
        {
            if (mn == "Sort" && args.Count == 1)
            {
                var sorted = (_model.GetTypeInfo(inv.ArgumentList.Arguments[0].Expression).Type as IArrayTypeSymbol)?.ElementType;
                return "Arrays.sort(" + args[0] + (sorted != null && sorted.IsValueType && sorted.SpecialType != SpecialType.None && sorted.SpecialType != SpecialType.System_Decimal ? "" : ", CsRuntime.defaultOrder()") + ")";
            }
            if (mn == "IndexOf") return "Arrays.asList(" + args[0] + ").indexOf(" + args[1] + ")";
        }

        var trapKey = owner + "#" + mn + "(" + args.Count + ")";
        _traps[trapKey] = "unmapped .NET BCL method";
        return "CsRuntime." + TrapType(sym.ReturnType) + "trap(" + Json(trapKey) + ")";
    }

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
        // Storing a struct stores a copy; a new value needs none.
        if (srcType != null && _structs.Contains(srcType) &&
            !(expr is ObjectCreationExpressionSyntax) &&
            !(expr is ImplicitObjectCreationExpressionSyntax) &&
            !(expr is DefaultExpressionSyntax) &&
            !(expr is InvocationExpressionSyntax))
            return emitted + ".copy()";
        if (targetType == null) return emitted;
        if (srcType == null || SymbolEqualityComparer.Default.Equals(srcType, targetType)) return emitted;
        if (expr is LiteralExpressionSyntax lit && lit.IsKind(SyntaxKind.NullLiteralExpression)) return emitted;
        if (targetType is INamedTypeSymbol tnt && tnt.OriginalDefinition.SpecialType == SpecialType.System_Nullable_T)
            targetType = tnt.TypeArguments[0];
        if (srcType is INamedTypeSymbol snt && snt.OriginalDefinition.SpecialType == SpecialType.System_Nullable_T)
            srcType = snt.TypeArguments[0];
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
        if (full == "System.Collections.Generic.List<T>") return "new ArrayList" + targs + "(" + args + ")";
        if (full == "System.Collections.Generic.Dictionary<TKey, TValue>") return "new LinkedHashMap" + targs + "(" + args + ")";
        if (full == "System.Collections.Generic.SortedDictionary<TKey, TValue>") return args == "" ? "new TreeMap" + targs + "(CsRuntime.defaultOrder())" : SortedFrom(full);
        if (full == "System.Collections.Generic.SortedSet<T>") return args == "" ? "new TreeSet" + targs + "(CsRuntime.defaultOrder())" : SortedFrom(full);
        if (full == "System.Collections.Generic.HashSet<T>") return "new LinkedHashSet" + targs + "(" + args + ")";
        if (full == "System.Collections.Generic.Queue<T>") return "new ArrayDeque" + targs + "(" + args + ")";
        if (full == "System.Collections.Generic.Stack<T>") return "new ArrayDeque" + targs + "(" + args + ")";
        return "new " + JavaType(ty) + "(" + args + ")";
    }

    static string EmitObjectCreation(ObjectCreationExpressionSyntax oc)
    {
        var ty = (_model.GetTypeInfo(oc).Type ?? _model.GetSymbolInfo(oc.Type).Symbol as ITypeSymbol) as INamedTypeSymbol;
        var args = oc.ArgumentList != null ? string.Join(", ", oc.ArgumentList.Arguments.Select(a => EmitExpr(a.Expression))) : "";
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
            return "new ArrayList" + targs + "(Arrays.asList(" + items + "))";
        }
        if (full == "System.Collections.Generic.HashSet<T>" || full == "System.Collections.Generic.SortedSet<T>")
        {
            var elemTy = ty != null && ty.TypeArguments.Length > 0 ? ty.TypeArguments[0] : null;
            var impl = full.Contains("Sorted") ? "TreeSet" : "LinkedHashSet";
            var items = string.Join(", ", initializer.Expressions.Select(e => EmitExprForType(e, elemTy)));
            if (impl == "TreeSet") return "((Supplier<" + JavaType(ty) + ">)(() -> { var _s" + (++_tmp) + " = new TreeSet" + targs + "(CsRuntime.defaultOrder()); _s" + _tmp + ".addAll(Arrays.asList(" + items + ")); return _s" + _tmp + "; })).get()";
            return "new " + impl + targs + "(Arrays.asList(" + items + "))";
        }
        if (full == "System.Collections.Generic.Dictionary<TKey, TValue>" || full == "System.Collections.Generic.SortedDictionary<TKey, TValue>")
        {
            var mv = "_m" + (++_tmp);
            var mType = JavaType(ty);
            var impl = full.Contains("Sorted") ? "TreeMap" : "LinkedHashMap";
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
                    var rv = EmitExpr(kv.Right);
                    var rty = _model.GetTypeInfo(kv.Right).Type;
                    if (rty != null && _structs.Contains(rty) &&
                        !(kv.Right is ObjectCreationExpressionSyntax) &&
                        !(kv.Right is ImplicitObjectCreationExpressionSyntax) &&
                        !(kv.Right is DefaultExpressionSyntax) &&
                        !(kv.Right is InvocationExpressionSyntax))
                    {
                        rv += ".copy()";
                    }
                    if (fsym is IPropertySymbol)
                        assigns.Add(ov + ".set_" + SafeId(fid.Identifier.Text) + "(" + rv + ");");
                    else
                        assigns.Add(ov + "." + SafeId(fid.Identifier.Text) + " = " + rv + ";");
                }
            }
            if (assigns.Count > 0)
                return "((Supplier<" + oType + ">)(() -> { " + oType + " " + ov + " = " + ctor + "; " + string.Join(" ", assigns) + " return " + ov + "; })).get()";
        }
        return ctor;
    }

    static string EmitImplicitObjectCreation(ImplicitObjectCreationExpressionSyntax ioc)
    {
        var ty = _model.GetTypeInfo(ioc).Type as INamedTypeSymbol;
        var args = ioc.ArgumentList != null ? string.Join(", ", ioc.ArgumentList.Arguments.Select(a => EmitExpr(a.Expression))) : "";
        var full = ty?.ConstructedFrom.ToDisplayString() ?? "";
        var ctor = CollectionCtor(ty, full, args);
        return ApplyInitializer(ctor, ty, full, ioc.Initializer);
    }

    static string EmitArrayCreation(ArrayCreationExpressionSyntax ac)
    {
        var ty = JavaType(_model.GetTypeInfo(ac.Type).Type);
        if (ac.Initializer != null)
            return "new " + ty + " { " + string.Join(", ", ac.Initializer.Expressions.Select(EmitExpr)) + " }";
        var elem = JavaType(((IArrayTypeSymbol)_model.GetTypeInfo(ac.Type).Type).ElementType);
        var ranks = ac.Type.RankSpecifiers[0].Sizes.Select(EmitExpr);
        return "new " + elem + "[" + string.Join("][", ranks) + "]";
    }

    static string EmitSwitchExpr(SwitchExpressionSyntax sx)
    {
        var sel = EmitExpr(sx.GoverningExpression);
        var sb = new StringBuilder("(switch (" + sel + ") { ");
        foreach (var arm in sx.Arms)
        {
            if (arm.WhenClause != null || !(arm.Pattern is DiscardPatternSyntax || arm.Pattern is ConstantPatternSyntax))
                _errors.Add(arm.GetLocation() + ": unsupported pattern in a switch expression: " + arm.Pattern + " " + arm.WhenClause);
            if (arm.Pattern is DiscardPatternSyntax) sb.Append("default -> ").Append(EmitExpr(arm.Expression)).Append("; ");
            else if (arm.Pattern is ConstantPatternSyntax cp) sb.Append("case ").Append(EmitExpr(cp.Expression)).Append(" -> ").Append(EmitExpr(arm.Expression)).Append("; ");
        }
        return sb.Append("})").ToString();
    }
}
