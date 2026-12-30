using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using static Microsoft.CodeAnalysis.CSharp.SyntaxFactory;

// A method with yield becomes a machine of numbered steps, as the C# compiler does it: each ``yield return`` leaves the
// machine and the next element continues behind it. The names here stand for classes of CsRuntime.
static partial class CSharpJavaTranslator
{
    const string LoweredSpace = "UmigLowered";
    const string LoweredTypes = @"namespace " + LoweredSpace + @" {
    static class Iterators {
        public static System.Collections.Generic.IEnumerable<T> Of<T>(System.Func<System.Func<Steps<T>, bool>> start) => null;
        public static System.Collections.Generic.IEnumerator<T> One<T>(System.Func<System.Func<Steps<T>, bool>> start) => null;
        public static Walk<T> Over<T>(System.Collections.Generic.IEnumerable<T> all) => null;
    }
    static class Tasks {
        public static System.Threading.Tasks.Task Async(System.Action body) => null;
        public static System.Threading.Tasks.Task<T> AsyncOf<T>(System.Func<T> body) => null;
        public static System.Threading.Tasks.Task Now(System.Action body) => null;
        public static System.Threading.Tasks.Task<T> NowOf<T>(System.Func<T> body) => null;
        public static System.Threading.Tasks.ValueTask AsyncValue(System.Action body) => default;
        public static System.Threading.Tasks.ValueTask<T> AsyncValueOf<T>(System.Func<T> body) => default;
        public static System.Threading.Tasks.ValueTask NowValue(System.Action body) => default;
        public static System.Threading.Tasks.ValueTask<T> NowValueOf<T>(System.Func<T> body) => default;
        public static void Await(System.Threading.Tasks.Task task) { }
        public static void Await(System.Threading.Tasks.ValueTask task) { }
        public static T AwaitOf<T>(System.Threading.Tasks.Task<T> task) => default;
        public static T AwaitOf<T>(System.Threading.Tasks.ValueTask<T> task) => default;
        public static void Blocked(System.Threading.Tasks.Task task) { }
        public static void Blocked(System.Threading.Tasks.ValueTask task) { }
        public static T BlockedOf<T>(System.Threading.Tasks.Task<T> task) => default;
        public static T BlockedOf<T>(System.Threading.Tasks.ValueTask<T> task) => default;
        public static void Yielded() { }
        public static void Main(System.Func<System.Threading.Tasks.Task> body) { }
        public static T MainOf<T>(System.Func<System.Threading.Tasks.Task<T>> body) => default;
        public static System.Threading.Tasks.Task WhenAll(System.Collections.Generic.IEnumerable<System.Threading.Tasks.Task> tasks) => null;
        public static System.Threading.Tasks.Task<T[]> WhenAllOf<T>(System.Collections.Generic.IEnumerable<System.Threading.Tasks.Task<T>> tasks) => null;
        public static System.Threading.Tasks.Task<System.Threading.Tasks.Task> WhenAny(System.Collections.Generic.IEnumerable<System.Threading.Tasks.Task> tasks) => null;
        public static System.Threading.Tasks.Task<System.Threading.Tasks.Task<T>> WhenAnyOf<T>(System.Collections.Generic.IEnumerable<System.Threading.Tasks.Task<T>> tasks) => null;
        public static void WaitAll(System.Collections.Generic.IEnumerable<System.Threading.Tasks.Task> tasks) { }
        public static int WaitAny(System.Collections.Generic.IEnumerable<System.Threading.Tasks.Task> tasks) => 0;
    }
    sealed class Steps<T> { public int State; public bool Yield(T value) => true; public bool End() => false; }
    sealed class Walk<T> { public bool Next() => false; public T Value() => default; }
}";
    static bool IsLowered(ISymbol s) => s?.ContainingNamespace?.Name == LoweredSpace;

    static CSharpCompilation LowerIterators(CSharpCompilation comp)
    {
        var known = comp.SyntaxTrees.Any(t => t.FilePath == LoweredSpace + ".g.cs");
        while (true)
        {
            var found = false;
            var before = comp;
            // One without another iterator in it at a time per file; the next round takes the ones around it.
            comp = Rewrite(comp, "iterator", (model, root) =>
            {
                var bodies = root.DescendantNodes().OfType<BlockSyntax>().Where(b => OwnerOf(b) && OwnYields(b).Any()).ToList();
                var inner = bodies.Where(b => !bodies.Any(o => o != b && b.Span.Contains(o.Span))).ToList();
                if (inner.Count == 0) return root;
                found = true;
                return root.ReplaceNodes(inner, (old, _) => new IteratorMaker(model, old).Make());
            }, known ? null : LoweredTypes);
            if (!found || _errors.Count > 0 || comp == before) return comp;
            known = true;
        }
    }

    static bool OwnerOf(BlockSyntax b) => b.Parent is MethodDeclarationSyntax || b.Parent is LocalFunctionStatementSyntax || b.Parent is AccessorDeclarationSyntax || b.Parent is OperatorDeclarationSyntax;
    static bool IsFunction(SyntaxNode n) => n is AnonymousFunctionExpressionSyntax || n is LocalFunctionStatementSyntax;
    static IEnumerable<SyntaxNode> Own(SyntaxNode node) => node.DescendantNodesAndSelf(n => n == node || !IsFunction(n)).Where(n => n == node || !IsFunction(n));
    static IEnumerable<YieldStatementSyntax> OwnYields(SyntaxNode node) => IsFunction(node) ? Enumerable.Empty<YieldStatementSyntax>() : Own(node).OfType<YieldStatementSyntax>();
    static bool Yields(SyntaxNode node) => OwnYields(node).Any(y => y.IsKind(SyntaxKind.YieldReturnStatement));

    sealed class IteratorMaker : CSharpSyntaxRewriter
    {
        readonly SemanticModel _of;
        readonly BlockSyntax _body;
        readonly Dictionary<ISymbol, string> _names = new Dictionary<ISymbol, string>(SymbolEqualityComparer.Default);
        readonly HashSet<ISymbol> _perRound = new HashSet<ISymbol>(SymbolEqualityComparer.Default);   // a new variable in each round of a loop, which a lambda keeps
        readonly HashSet<string> _taken;
        readonly List<StatementSyntax> _variables = new List<StatementSyntax>();
        readonly List<StatementSyntax> _functions = new List<StatementSyntax>();
        readonly SortedDictionary<int, List<StatementSyntax>> _steps = new SortedDictionary<int, List<StatementSyntax>>();
        readonly Dictionary<SyntaxNode, int> _breaks = new Dictionary<SyntaxNode, int>(), _continues = new Dictionary<SyntaxNode, int>();
        List<StatementSyntax> _now;
        bool _open = true;   // whether the current step still goes on
        int _count;
        Dictionary<ISymbol, string> _kept = new Dictionary<ISymbol, string>(SymbolEqualityComparer.Default);
        SyntaxNode _leaf;

        public IteratorMaker(SemanticModel model, BlockSyntax body)
        {
            _of = model;
            _body = body;
            _taken = new HashSet<string>(body.SyntaxTree.GetRoot().DescendantTokens().Where(t => t.IsKind(SyntaxKind.IdentifierToken)).Select(t => t.ValueText));
        }

        SyntaxNode Refused(SyntaxNode at, string what) { _errors.Add(at.GetLocation() + ": unsupported " + what + " in an iterator"); return at; }
        string Free(string name) { var free = name; for (var i = 2; !_taken.Add(free); i++) free = name + "_" + i; return free; }
        static string Written(ITypeSymbol type) => type.ToDisplayString(SymbolDisplayFormat.FullyQualifiedFormat);

        public BlockSyntax Make()
        {
            var symbol = _of.GetDeclaredSymbol(_body.Parent) as IMethodSymbol;
            var result = symbol?.ReturnType as INamedTypeSymbol;
            var generic = result != null && result.TypeArguments.Length == 1;
            if (!generic || result.ContainingNamespace.ToDisplayString() != "System.Collections.Generic" || result.Name != "IEnumerable" && result.Name != "IEnumerator") { Refused(_body, "result " + result); return _body; }
            if (!symbol.IsStatic && symbol.ContainingType.TypeKind == TypeKind.Struct) { Refused(_body, "struct " + symbol.ContainingType.Name); return _body; }
            foreach (var p in symbol.Parameters)
                if (Changed(p) || p.Type.IsValueType && p.Type.TypeKind == TypeKind.Struct && p.Type.SpecialType == SpecialType.None && p.Type.DeclaringSyntaxReferences.Length > 0)
                {
                    _names[p] = Free(p.Name);
                    _variables.Add(ParseStatement(Written(p.Type) + " " + _names[p] + " = " + Escape(p.Name) + ";\n"));
                }
            Start(Next());
            foreach (var s in _body.Statements) Flat(s);
            if (_open) _now.Add(ParseStatement("return _it.End();\n"));
            var type = Written(result.TypeArguments[0]);
            var cases = _steps.Select(s => SwitchSection(SingletonList<SwitchLabelSyntax>(CaseSwitchLabel(LiteralExpression(SyntaxKind.NumericLiteralExpression, Literal(s.Key)))), List(s.Value)));
            var machine = WhileStatement(LiteralExpression(SyntaxKind.TrueLiteralExpression), Block(SwitchStatement(ParseExpression("_it.State"), List(cases))));
            var inside = _variables.Concat(_functions).Append(ReturnStatement(SimpleLambdaExpression(Parameter(Identifier("_it")), Block(machine))));
            var call = InvocationExpression(ParseExpression("global::" + LoweredSpace + ".Iterators." + (result.Name == "IEnumerable" ? "Of" : "One") + "<" + type + ">"),
                ArgumentList(SingletonSeparatedList(Argument(ParenthesizedLambdaExpression(Block(inside))))));
            return Block(ReturnStatement(call)).NormalizeWhitespace();
        }

        // ---- steps ----

        int Next() => _count++;
        void Start(int step) { _steps[step] = _now = new List<StatementSyntax>(); _open = true; }
        void Goto(int step) { if (_open) _now.AddRange(Jump(step)); _open = false; }
        static StatementSyntax[] Jump(int step) => new[] { ParseStatement("_it.State = " + step + ";"), ParseStatement("continue;") };
        static ExpressionSyntax Not(ExpressionSyntax e) => PrefixUnaryExpression(SyntaxKind.LogicalNotExpression, ParenthesizedExpression(e));

        void Flat(StatementSyntax st)
        {
            if (!_open) { if (!Yields(st)) return; Start(Next()); }   // not reached
            if (st is LocalFunctionStatementSyntax f) { Function(f); return; }
            if (!Yields(st)) { Plain(st); return; }
            switch (st)
            {
                case YieldStatementSyntax y:
                {
                    var after = Next();
                    var value = Part(y, () => (ExpressionSyntax)Visit(y.Expression), out var before);
                    _now.AddRange(before);
                    _now.Add(ParseStatement("_it.State = " + after + ";"));
                    _now.Add(ReturnStatement(InvocationExpression(ParseExpression("_it.Yield"), ArgumentList(SingletonSeparatedList(Argument(value))))));
                    Start(after);
                    return;
                }
                case BlockSyntax b: foreach (var s in b.Statements) Flat(s); return;
                case IfStatementSyntax i:
                {
                    var other = Next();
                    var end = i.Else == null ? other : Next();
                    Test(i.Condition, i, other, i.Statement);
                    Flat(i.Statement);
                    Goto(end);
                    if (i.Else != null) { Start(other); Flat(i.Else.Statement); Goto(end); }
                    Start(end);
                    return;
                }
                case WhileStatementSyntax w:
                {
                    int test = Next(), end = Next();
                    Goto(test); Start(test);
                    Loop(w, end, test);
                    Test(w.Condition, w, end, w.Statement);
                    Flat(w.Statement);
                    Goto(test); Start(end);
                    return;
                }
                case DoStatementSyntax d:
                {
                    int again = Next(), test = Next(), end = Next();
                    Goto(again); Start(again);
                    Loop(d, end, test);
                    Flat(d.Statement);
                    Goto(test); Start(test);
                    Test(d.Condition, d, end, null);
                    Goto(again); Start(end);
                    return;
                }
                case ForStatementSyntax l:
                {
                    int test = Next(), step = Next(), end = Next();
                    if (l.Declaration != null) Declare(l.Declaration, l);
                    foreach (var e in l.Initializers) Value(e);
                    Goto(test); Start(test);
                    Loop(l, end, step);
                    if (l.Condition != null) Test(l.Condition, l, end, l.Statement);
                    Flat(l.Statement);
                    Goto(step); Start(step);
                    foreach (var e in l.Incrementors) Value(e);
                    Goto(test); Start(end);
                    return;
                }
                case CommonForEachStatementSyntax each: Each(each); return;
                case SwitchStatementSyntax sw: Choose(sw); return;
            }
            Refused(st, st.Kind() + " around a yield return");
        }

        void Loop(SyntaxNode loop, int end, int next) { _breaks[loop] = end; _continues[loop] = next; }

        // Leaves for ``no`` unless the condition holds. A variable of a pattern in it moves out of the condition.
        void Test(ExpressionSyntax condition, StatementSyntax whole, int no, StatementSyntax then)
        {
            foreach (var d in condition.DescendantNodesAndSelf().OfType<SingleVariableDesignationSyntax>())
                if (_of.GetDeclaredSymbol(d) is ILocalSymbol v && Uses(v).Any(u => !condition.Span.Contains(u.Span))) Hoist(v, d);
            var found = condition.DescendantNodesAndSelf().OfType<SingleVariableDesignationSyntax>().Where(d => !(d.Parent is DeclarationExpressionSyntax)).Select(d => _of.GetDeclaredSymbol(d)).ToList();
            var code = Part(condition, () => (ExpressionSyntax)Visit(condition), out var before);
            _now.AddRange(before);
            _now.Add(IfStatement(Not(code), Block(Jump(no))));
            foreach (var v in found)
            {
                var uses = Uses(v).Where(u => !condition.Span.Contains(u.Span)).ToList();
                if (uses.Count == 0) continue;
                if (uses.All(u => then != null && then.Span.Contains(u.Span))) _now.Add(ParseStatement(_names[v] + " = " + Escape(v.Name) + ";"));
                else Refused(condition, "variable of a pattern that is used behind the condition, " + v.Name);
            }
        }

        void Each(CommonForEachStatementSyntax each)
        {
            int test = Next(), end = Next();
            var type = _of.GetTypeInfo(each.Expression).Type;
            var info = _of.GetForEachStatementInfo(each);
            if (!each.AwaitKeyword.IsKind(SyntaxKind.None) || info.ElementType == null) { Refused(each, "foreach over " + type); return; }
            ExpressionSyntax value;
            if (type is IArrayTypeSymbol array)
            {
                if (array.Rank > 1) { Refused(each, "foreach over " + type); return; }
                var all = Free("all");
                var at = Free("at");
                _variables.Add(ParseStatement(Written(type) + " " + all + " = null;"));
                _variables.Add(ParseStatement("int " + at + " = 0;"));
                Set(all, each.Expression);
                _now.Add(ParseStatement(at + " = 0;"));
                Goto(test); Start(test);
                _now.Add(ParseStatement("if (" + at + " >= " + all + ".Length) { _it.State = " + end + "; continue; }"));
                value = ParseExpression(all + "[" + at + "++]");
            }
            else
            {
                var whole = _of.Compilation.GetTypeByMetadataName("System.Collections.Generic.IEnumerable`1").Construct(info.ElementType);
                if (type == null || !_of.Compilation.ClassifyConversion(type, whole).IsImplicit) { Refused(each, "foreach over " + type); return; }
                var walk = Free("walk");
                var element = Written(info.ElementType);
                _variables.Add(ParseStatement("global::" + LoweredSpace + ".Walk<" + element + "> " + walk + " = null;"));
                var from = Part(each.Expression, () => (ExpressionSyntax)Visit(each.Expression), out var before);
                _now.AddRange(before);
                _now.Add(Assign(walk, InvocationExpression(ParseExpression("global::" + LoweredSpace + ".Iterators.Over<" + element + ">"), ArgumentList(SingletonSeparatedList(Argument(from))))));
                Goto(test); Start(test);
                _now.Add(ParseStatement("if (!" + walk + ".Next()) { _it.State = " + end + "; continue; }"));
                value = ParseExpression(walk + ".Value()");
            }
            Loop(each, end, test);
            if (each is ForEachStatementSyntax one)
            {
                var item = (ILocalSymbol)_of.GetDeclaredSymbol(one);
                Hoist(item, one);
                if (!SymbolEqualityComparer.Default.Equals(item.Type, info.ElementType)) value = CastExpression(ParseTypeName(Written(item.Type)), value);
                _now.Add(Assign(_names[item], value));
            }
            else
            {
                var into = ((ForEachVariableStatementSyntax)each).Variable;
                foreach (var d in into.DescendantNodes().OfType<SingleVariableDesignationSyntax>()) Hoist((ILocalSymbol)_of.GetDeclaredSymbol(d), d);
                _now.Add(ExpressionStatement(AssignmentExpression(SyntaxKind.SimpleAssignmentExpression, (ExpressionSyntax)Visit(into), value)));
            }
            Flat(each.Statement);
            Goto(test); Start(end);
        }

        void Choose(SwitchStatementSyntax sw)
        {
            var end = Next();
            _breaks[sw] = end;
            if (sw.Sections.SelectMany(s => s.Labels).Any(l => l.DescendantNodes().OfType<SingleVariableDesignationSyntax>().Any())) { Refused(sw, "switch with variables in its patterns"); return; }
            var steps = sw.Sections.Select(_ => Next()).ToList();
            var on = Part(sw.Expression, () => (ExpressionSyntax)Visit(sw.Expression), out var before);
            _now.AddRange(before);
            var sections = sw.Sections.Select((s, i) => SwitchSection(List(s.Labels.Select(l => (SwitchLabelSyntax)Visit(l))), List<StatementSyntax>(Jump(steps[i])))).ToList();
            if (!sw.Sections.SelectMany(s => s.Labels).Any(l => l is DefaultSwitchLabelSyntax)) sections.Add(SwitchSection(SingletonList<SwitchLabelSyntax>(DefaultSwitchLabel()), List<StatementSyntax>(Jump(end))));
            _now.Add(SwitchStatement(on, List(sections)));
            _open = false;
            for (var i = 0; i < steps.Count; i++)
            {
                Start(steps[i]);
                foreach (var s in sw.Sections[i].Statements) Flat(s);
                Goto(end);
            }
            Start(end);
        }

        void Function(LocalFunctionStatementSyntax f)
        {
            foreach (var id in f.DescendantNodes().OfType<IdentifierNameSyntax>())
                if (_of.GetSymbolInfo(id).Symbol is ILocalSymbol v && !f.Span.Contains(Home(v)) && LoopAround(v) != null) Refused(id, "local function that uses " + v.Name + " of a loop");
            _functions.Add((StatementSyntax)Visit(f));
        }

        // ---- statements that run in one go ----

        void Plain(StatementSyntax st)
        {
            if (st is LocalDeclarationStatementSyntax ld)
            {
                if (ld.IsConst) { _variables.Add((StatementSyntax)Visit(ld)); return; }
                if (!ld.UsingKeyword.IsKind(SyntaxKind.None) || ld.Declaration.Type is RefTypeSyntax) { Refused(ld, ld.Declaration.Type is RefTypeSyntax ? "ref variable" : "using"); return; }
                Declare(ld.Declaration, ld);
                return;
            }
            if (st is BlockSyntax b) { foreach (var s in b.Statements) Flat(s); return; }
            if (Own(st).Any(n => n is GotoStatementSyntax)) { Refused(st, "goto"); return; }
            foreach (var d in st.DescendantNodes().OfType<SingleVariableDesignationSyntax>())
                if (_of.GetDeclaredSymbol(d) is ILocalSymbol v && Uses(v).Any(u => !st.Span.Contains(u.Span))) Hoist(v, d);
            var code = Part(st, () => (StatementSyntax)Visit(st), out var before);
            _now.AddRange(before);
            _now.Add(code);
            // A pattern cannot store into an existing variable: copy it behind the statement.
            foreach (var d in st.DescendantNodes().OfType<SingleVariableDesignationSyntax>().Where(d => !(d.Parent is DeclarationExpressionSyntax || d.Parent is ParenthesizedVariableDesignationSyntax)))
                if (_of.GetDeclaredSymbol(d) is ILocalSymbol v && _names.ContainsKey(v)) _now.Add(ParseStatement(_names[v] + " = " + Escape(v.Name) + ";"));
            _open = _of.AnalyzeControlFlow(st).EndPointIsReachable;
        }

        void Value(ExpressionSyntax e)
        {
            var code = Part(e, () => (ExpressionSyntax)Visit(e), out var before);
            _now.AddRange(before);
            _now.Add(ExpressionStatement(code));
        }

        void Set(string name, ExpressionSyntax e)
        {
            var code = Part(e, () => (ExpressionSyntax)Visit(e), out var before);
            _now.AddRange(before);
            _now.Add(Assign(name, code));
        }
        static StatementSyntax Assign(string name, ExpressionSyntax value) => ExpressionStatement(AssignmentExpression(SyntaxKind.SimpleAssignmentExpression, IdentifierName(name), value));

        void Declare(VariableDeclarationSyntax all, SyntaxNode where)
        {
            foreach (var v in all.Variables)
            {
                var symbol = (ILocalSymbol)_of.GetDeclaredSymbol(v);
                Hoist(symbol, where);
                if (v.Initializer == null) continue;
                if (v.Initializer.Value is InitializerExpressionSyntax items)
                    _now.Add(Assign(_names[symbol], ArrayCreationExpression((ArrayTypeSyntax)ParseTypeName(Written(symbol.Type)), (InitializerExpressionSyntax)Visit(items))));
                else Set(_names[symbol], v.Initializer.Value);
            }
        }

        // ---- variables ----

        static Microsoft.CodeAnalysis.Text.TextSpan Home(ISymbol v) => v.DeclaringSyntaxReferences[0].Span;
        IEnumerable<IdentifierNameSyntax> Uses(ISymbol v) => _body.DescendantNodes().OfType<IdentifierNameSyntax>().Where(i => i.Identifier.ValueText == v.Name && SymbolEqualityComparer.Default.Equals(_of.GetSymbolInfo(i).Symbol, v));
        bool Changed(ISymbol v) => Uses(v).Any(u =>
        {
            SyntaxNode top = u;
            while (top.Parent is ParenthesizedExpressionSyntax || top.Parent is ArgumentSyntax && top.Parent.Parent is TupleExpressionSyntax) top = top.Parent is ArgumentSyntax ? top.Parent.Parent : top.Parent;
            return top.Parent is AssignmentExpressionSyntax a && a.Left == top || top.Parent is PostfixUnaryExpressionSyntax p && !p.IsKind(SyntaxKind.SuppressNullableWarningExpression)
                || top.Parent is PrefixUnaryExpressionSyntax q && (q.IsKind(SyntaxKind.PreIncrementExpression) || q.IsKind(SyntaxKind.PreDecrementExpression))
                || top.Parent is ArgumentSyntax by && !by.RefKindKeyword.IsKind(SyntaxKind.None);
        });
        /// <summary>The loop, taken apart into steps, that makes this variable anew in each round.</summary>
        SyntaxNode LoopAround(ISymbol v)
        {
            var home = v.DeclaringSyntaxReferences[0].GetSyntax();
            for (var n = home; n != _body; n = n.Parent)
                if (Yields(n) && (n is WhileStatementSyntax || n is DoStatementSyntax || n is CommonForEachStatementSyntax || n is ForStatementSyntax l && !(l.Declaration != null && l.Declaration.Span.Contains(home.Span)))) return n;
            return null;
        }
        void Hoist(ILocalSymbol v, SyntaxNode at)
        {
            if (_names.ContainsKey(v)) return;
            var several = _taken.Contains(v.Name) && _body.DescendantTokens().Any(t => t.IsKind(SyntaxKind.IdentifierToken) && t.ValueText == v.Name && !Uses(v).Any(u => u.Identifier == t) && !Home(v).Contains(t.Span));
            _names[v] = several || at is SingleVariableDesignationSyntax ? Free(v.Name) : Escape(v.Name);
            _variables.Add(ParseStatement(Written(v.Type) + " " + _names[v] + " = default" + (v.Type.IsReferenceType || v.Type is ITypeParameterSymbol ? "!" : "") + ";"));
            var kept = Uses(v).Any(u => u.Ancestors().TakeWhile(n => n != _body).Any(n => IsFunction(n) && !n.Span.Contains(Home(v))));
            if (!kept || LoopAround(v) == null) return;
            var once = v.DeclaringSyntaxReferences[0].GetSyntax() is VariableDeclaratorSyntax d ? d.Initializer != null && !Changed(v) : !Changed(v);
            if (once) _perRound.Add(v);
            else Refused(at, "lambda that uses " + v.Name + ", which each round of a loop has anew and changes,");
        }

        /// <summary>Code that runs in one go. What its lambdas keep of this round of a loop is copied first.</summary>
        T Part<T>(SyntaxNode node, Func<T> make, out List<StatementSyntax> before)
        {
            before = new List<StatementSyntax>();
            _kept = new Dictionary<ISymbol, string>(SymbolEqualityComparer.Default);
            foreach (var f in node.DescendantNodes().Where(IsFunction))
                foreach (var id in f.DescendantNodes().OfType<IdentifierNameSyntax>())
                    if (_of.GetSymbolInfo(id).Symbol is ILocalSymbol v && _perRound.Contains(v) && !_kept.ContainsKey(v))
                    {
                        _kept[v] = Free(v.Name + "_kept");
                        before.Add(ParseStatement(Written(v.Type) + " " + _kept[v] + " = " + _names[v] + ";"));
                    }
            _leaf = node;
            var made = make();
            _leaf = null;
            _kept = new Dictionary<ISymbol, string>(SymbolEqualityComparer.Default);
            return made;
        }

        // ---- renaming ----

        string NameOf(ISymbol s)
        {
            if (s == null || !(s is ILocalSymbol || s is IParameterSymbol)) return null;
            if (_kept.TryGetValue(s, out var kept)) return kept;
            if (!_names.TryGetValue(s, out var name)) return null;
            // inside its own statement the variable of a pattern keeps its name
            return s.DeclaringSyntaxReferences[0].GetSyntax() is SingleVariableDesignationSyntax d && !(d.Parent is DeclarationExpressionSyntax || d.Parent is ParenthesizedVariableDesignationSyntax) && _leaf != null && _leaf.Span.Contains(d.Span) ? null : name;
        }
        public override SyntaxNode VisitIdentifierName(IdentifierNameSyntax node)
        {
            var name = NameOf(_of.GetSymbolInfo(node).Symbol);
            return name == null ? Marked(node, Meaning, Meant(_of, node)) : IdentifierName(name).WithTriviaFrom(node);
        }
        public override SyntaxNode VisitArgument(ArgumentSyntax node)
        {
            var made = (ArgumentSyntax)base.VisitArgument(node);
            return node.Parent is TupleExpressionSyntax && node.NameColon == null && node.Expression is IdentifierNameSyntax id && made.Expression.ToString() != id.ToString()
                && !(node.Parent.Parent is AssignmentExpressionSyntax a && a.Left == node.Parent) ? made.WithNameColon(NameColon(id.WithoutTrivia())) : made;
        }
        public override SyntaxNode VisitInvocationExpression(InvocationExpressionSyntax node)
            => _of.GetSymbolInfo(node).Symbol == null && _of.GetConstantValue(node).Value is string text ? LiteralExpression(SyntaxKind.StringLiteralExpression, Literal(text)) : base.VisitInvocationExpression(node);   // nameof
        public override SyntaxNode VisitDeclarationExpression(DeclarationExpressionSyntax node)
        {
            ExpressionSyntax Of(VariableDesignationSyntax d)
            {
                if (d is SingleVariableDesignationSyntax one) return _of.GetDeclaredSymbol(one) is ILocalSymbol v && _names.TryGetValue(v, out var name) ? IdentifierName(name) : null;
                if (d is DiscardDesignationSyntax) return IdentifierName("_");
                var parts = ((ParenthesizedVariableDesignationSyntax)d).Variables.Select(Of).ToList();
                return parts.Contains(null) ? null : TupleExpression(SeparatedList(parts.Select(Argument)));
            }
            return Of(node.Designation) ?? base.VisitDeclarationExpression(node);
        }

        // ---- jumps out of the statement ----

        SyntaxNode Target(SyntaxNode node, bool leaves)
        {
            for (var n = node.Parent; n != null && n != _body && !IsFunction(n); n = n.Parent)
                if (n is WhileStatementSyntax || n is DoStatementSyntax || n is ForStatementSyntax || n is CommonForEachStatementSyntax || leaves && n is SwitchStatementSyntax) return n;
            return null;
        }
        public override SyntaxNode VisitBreakStatement(BreakStatementSyntax node)
            => Target(node, true) is SyntaxNode to && _breaks.TryGetValue(to, out var step) ? Block(Jump(step)) : (SyntaxNode)node;
        public override SyntaxNode VisitContinueStatement(ContinueStatementSyntax node)
            => Target(node, false) is SyntaxNode to && _continues.TryGetValue(to, out var step) ? Block(Jump(step)) : (SyntaxNode)node;
        public override SyntaxNode VisitYieldStatement(YieldStatementSyntax node) => ParseStatement("return _it.End();");
    }
}
