using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using static Microsoft.CodeAnalysis.CSharp.SyntaxFactory;

// C# that Java has no words for, written as plainer C# before the translation. The result is compiled again,
// and every name in it has to mean what it meant before.
static partial class CSharpJavaTranslator
{
    const string Meaning = "umig-meaning", Typed = "umig-type";

    static CSharpCompilation Lower(CSharpCompilation comp)
    {
        comp = Rewrite(comp, "query", (model, root) => root.DescendantNodes().Any(n => n is QueryExpressionSyntax) ? new QueryRewriter(model).Visit(root) : root);
        if (_errors.Count > 0) return comp;
        comp = LowerAnonymous(comp);
        if (_errors.Count > 0) return comp;
        comp = LowerAsync(comp);
        return _errors.Count > 0 ? comp : LowerIterators(comp);
    }

    static CSharpCompilation Rewrite(CSharpCompilation comp, string what, Func<SemanticModel, SyntaxNode, SyntaxNode> change, string with = null)
    {
        var next = comp;
        foreach (var tree in comp.SyntaxTrees)
        {
            var root = tree.GetRoot();
            var made = change(comp.GetSemanticModel(tree), root);
            if (made == root) continue;
            made = Marking.Without(made, root);   // what an earlier change had to keep, was checked then
            next = next.ReplaceSyntaxTree(tree, tree.WithRootAndOptions(made, tree.Options));
        }
        if (next == comp || _errors.Count > 0) return comp;
        if (with != null) next = next.AddSyntaxTrees(CSharpSyntaxTree.ParseText(with, (CSharpParseOptions)comp.SyntaxTrees.First().Options, LoweredSpace + ".g.cs", Encoding.UTF8));
        var broken = next.GetDiagnostics().FirstOrDefault(d => d.Severity == DiagnosticSeverity.Error);
        if (broken != null) { _errors.Add(broken.Location + ": unsupported " + what + ": " + broken.GetMessage()); return comp; }
        foreach (var tree in next.SyntaxTrees)
        {
            var model = next.GetSemanticModel(tree);
            foreach (var node in tree.GetRoot().GetAnnotatedNodes(Meaning))
                if (node.GetAnnotations(Meaning).Last().Data != Meant(model, node)) _errors.Add(node.GetLocation() + ": unsupported " + what + ", in which " + node + " would mean something else");
            foreach (var node in tree.GetRoot().GetAnnotatedNodes(Typed))
                if (node.GetAnnotations(Typed).Last().Data != model.GetTypeInfo(node).Type?.ToDisplayString()) _errors.Add(node.GetLocation() + ": unsupported " + what + " of the type " + node.GetAnnotations(Typed).Last().Data);
        }
        return next;
    }

    static class Marking
    {
        /// <summary>``made`` without the marks that ``before`` already had.</summary>
        public static SyntaxNode Without(SyntaxNode made, SyntaxNode before)
        {
            var old = new HashSet<SyntaxAnnotation>(before.GetAnnotatedNodes(Meaning).Concat(before.GetAnnotatedNodes(Typed)).SelectMany(n => n.GetAnnotations(Meaning).Concat(n.GetAnnotations(Typed))));
            if (old.Count == 0) return made;
            var nodes = made.GetAnnotatedNodes(Meaning).Concat(made.GetAnnotatedNodes(Typed)).Where(n => n.GetAnnotations(Meaning).Concat(n.GetAnnotations(Typed)).Any(old.Contains)).Distinct().ToList();
            return made.ReplaceNodes(nodes, (_, n) => n.WithoutAnnotations(n.GetAnnotations(Meaning).Concat(n.GetAnnotations(Typed)).Where(old.Contains).ToArray()));
        }
    }

    static string Meant(SemanticModel model, SyntaxNode name) => model.GetSymbolInfo(name).Symbol?.ToDisplayString() ?? "";
    static T Marked<T>(T node, string kind, string data) where T : SyntaxNode => node.WithoutAnnotations(kind).WithAdditionalAnnotations(new SyntaxAnnotation(kind, data));

    // ---- queries in query syntax -----------------------------------------------------------------------------------

    /// <summary>``from x in a where p select e`` as the calls that the language defines for it.</summary>
    sealed class QueryRewriter : CSharpSyntaxRewriter
    {
        readonly SemanticModel _of;
        readonly Dictionary<ISymbol, ExpressionSyntax> _at = new Dictionary<ISymbol, ExpressionSyntax>(SymbolEqualityComparer.Default);   // how to read each range variable here
        int _made, _inside;

        public QueryRewriter(SemanticModel model) { _of = model; }

        public override SyntaxNode VisitIdentifierName(IdentifierNameSyntax node)
        {
            if (_inside == 0) return node;
            var symbol = _of.GetSymbolInfo(node).Symbol;
            if (symbol is IRangeVariableSymbol && _at.TryGetValue(symbol, out var read)) return read;
            return Marked(node, Meaning, Meant(_of, node));
        }

        public override SyntaxNode VisitQueryExpression(QueryExpressionSyntax query)
        {
            _inside++;
            var from = query.FromClause;
            var one = Named(from, from.Identifier);
            var code = Body(Source(from.Expression, from.Type), new List<ISymbol> { one }, query.Body);
            _inside--;
            return Marked(ParenthesizedExpression(code), Typed, _of.GetTypeInfo(query).Type?.ToDisplayString()).WithTriviaFrom(query);
        }

        ISymbol Named(SyntaxNode clause, SyntaxToken name)
        {
            var symbol = _of.GetDeclaredSymbol(clause);
            _at[symbol] = IdentifierName(name.WithoutTrivia());
            return symbol;
        }

        ExpressionSyntax Plain(ExpressionSyntax e) => ((ExpressionSyntax)Visit(e)).WithoutLeadingTrivia().WithoutTrailingTrivia();

        ExpressionSyntax Source(ExpressionSyntax e, TypeSyntax type)
        {
            var code = Plain(e);
            return type == null ? code : Invoke(code, GenericName(Identifier("Cast"), TypeArgumentList(SingletonSeparatedList(((TypeSyntax)Visit(type)).WithoutTrivia()))));
        }

        static ExpressionSyntax Invoke(ExpressionSyntax on, SimpleNameSyntax name, params ExpressionSyntax[] args)
            => InvocationExpression(MemberAccessExpression(SyntaxKind.SimpleMemberAccessExpression, on is InvocationExpressionSyntax || on is SimpleNameSyntax || on is MemberAccessExpressionSyntax || on is ParenthesizedExpressionSyntax ? on : ParenthesizedExpression(on), name),
                ArgumentList(SeparatedList(args.Select(Argument))));
        static ExpressionSyntax Invoke(ExpressionSyntax on, string name, params ExpressionSyntax[] args) => Invoke(on, IdentifierName(name), args);
        static ExpressionSyntax Lambda(SyntaxToken parameter, ExpressionSyntax body) => SimpleLambdaExpression(Parameter(parameter), body);
        static ExpressionSyntax Lambda(SyntaxToken first, SyntaxToken second, ExpressionSyntax body)
            => ParenthesizedLambdaExpression(ParameterList(SeparatedList(new[] { Parameter(first), Parameter(second) })), body);

        // The range variables so far as one value.
        ExpressionSyntax All(List<ISymbol> vars, SyntaxToken name, ExpressionSyntax value)
        {
            var parts = vars.Select(v => AnonymousObjectMemberDeclarator(NameEquals(IdentifierName(Escaped(v.Name))), _at[v])).ToList();
            parts.Add(AnonymousObjectMemberDeclarator(NameEquals(IdentifierName(name.WithoutTrivia())), value));
            return AnonymousObjectCreationExpression(SeparatedList(parts));
        }
        static SyntaxToken Escaped(string name) => SyntaxFacts.GetKeywordKind(name) == SyntaxKind.None ? Identifier(name) : VerbatimIdentifier(default, name, name, default);

        /// <summary>The parameter of the next lambda; from two variables on they are its properties.</summary>
        SyntaxToken Row(List<ISymbol> vars) => vars.Count == 1 ? ((IdentifierNameSyntax)_at[vars[0]]).Identifier : Identifier("_q" + _made);
        void Together(List<ISymbol> vars)
        {
            _made++;
            foreach (var v in vars) _at[v] = MemberAccessExpression(SyntaxKind.SimpleMemberAccessExpression, IdentifierName("_q" + _made), IdentifierName(Escaped(v.Name)));
        }

        ExpressionSyntax Body(ExpressionSyntax code, List<ISymbol> vars, QueryBodySyntax body)
        {
            var last = body.SelectOrGroup as SelectClauseSyntax;
            for (var i = 0; i < body.Clauses.Count; i++)
            {
                var clause = body.Clauses[i];
                var ends = i == body.Clauses.Count - 1 && last != null;   // its value can be made right here
                var row = Row(vars);
                if (clause is WhereClauseSyntax where) code = Invoke(code, "Where", Lambda(row, Plain(where.Condition)));
                else if (clause is LetClauseSyntax let)
                {
                    var value = Plain(let.Expression);
                    code = Invoke(code, "Select", Lambda(row, All(vars, let.Identifier, value)));
                    vars.Add(Named(let, let.Identifier));
                    Together(vars);
                }
                else if (clause is OrderByClauseSyntax order)
                    foreach (var o in order.Orderings)
                        code = Invoke(code, (o == order.Orderings[0] ? "OrderBy" : "ThenBy") + (o.IsKind(SyntaxKind.DescendingOrdering) ? "Descending" : ""), Lambda(row, Plain(o.Expression)));
                else if (clause is FromClauseSyntax from)
                {
                    var many = Source(from.Expression, from.Type);
                    var next = Named(from, from.Identifier);
                    var each = Invoke(many, "Select", Lambda(from.Identifier.WithoutTrivia(), ends ? Plain(last.Expression) : All(vars, from.Identifier, _at[next])));
                    code = Invoke(code, "SelectMany", Lambda(row, each));
                    vars.Add(next);
                    if (ends) return Continued(code, body);
                    Together(vars);
                }
                else if (clause is JoinClauseSyntax join)
                {
                    var with = Source(join.InExpression, join.Type);
                    var left = Plain(join.LeftExpression);
                    var next = Named(join, join.Identifier);
                    var right = Plain(join.RightExpression);
                    var name = join.Identifier.WithoutTrivia();
                    if (join.Into != null) { next = Named(join.Into, join.Into.Identifier); name = join.Into.Identifier.WithoutTrivia(); }
                    code = Invoke(code, join.Into != null ? "GroupJoin" : "Join", with, Lambda(row, left), Lambda(join.Identifier.WithoutTrivia(), right),
                        Lambda(row, name, ends ? Plain(last.Expression) : All(vars, name, _at[next])));
                    vars.Add(next);
                    if (ends) return Continued(code, body);
                    Together(vars);
                }
            }
            var of = Row(vars);
            bool Itself(ExpressionSyntax e) => vars.Count == 1 && SymbolEqualityComparer.Default.Equals(_of.GetSymbolInfo(e).Symbol, vars[0]);
            if (last != null)
            {
                if (!Itself(last.Expression) || body.Clauses.Count == 0) code = Invoke(code, "Select", Lambda(of, Plain(last.Expression)));
            }
            else
            {
                var group = (GroupClauseSyntax)body.SelectOrGroup;
                var value = Itself(group.GroupExpression) ? null : Plain(group.GroupExpression);
                var key = Lambda(of, Plain(group.ByExpression));
                code = value == null ? Invoke(code, "GroupBy", key) : Invoke(code, "GroupBy", key, Lambda(of, value));
            }
            return Continued(code, body);
        }

        ExpressionSyntax Continued(ExpressionSyntax code, QueryBodySyntax body)
            => body.Continuation == null ? code : Body(code, new List<ISymbol> { Named(body.Continuation, body.Continuation.Identifier) }, body.Continuation.Body);
    }

    // ---- anonymous types -------------------------------------------------------------------------------------------

    /// <summary>``new { A = 1 }`` as an object of a generated record. As in C#, the same names in the same order are one type.</summary>
    static CSharpCompilation LowerAnonymous(CSharpCompilation comp)
    {
        var shapes = new Dictionary<string, string>();   // names -> type
        var taken = new HashSet<string>(comp.SyntaxTrees.SelectMany(t => t.GetRoot().DescendantTokens()).Where(t => t.IsKind(SyntaxKind.IdentifierToken)).Select(t => t.ValueText));
        var text = new StringBuilder();
        string Free(string name) { while (!taken.Add(name)) name += "_"; return name; }
        string home = null;
        string Shape(string[] names)
        {
            var key = string.Join(",", names);
            if (shapes.TryGetValue(key, out var known)) return known;
            home = home ?? Free("Anonymous");
            var type = Free("Anonymous" + (shapes.Count + 1));
            var generic = string.Join(", ", names.Select((_, i) => "T" + i));
            var parameters = string.Join(", ", names.Select((n, i) => "T" + i + " " + Escape(n)));
            text.Append("sealed record " + type + "<" + generic + ">(" + parameters + ") { public override string ToString() => $\"{{ " + string.Join(", ", names.Select(n => n + " = {" + Escape(n) + "}")) + " }}\"; }\n");
            return shapes[key] = type;
        }
        var next = comp;
        foreach (var tree in comp.SyntaxTrees)
        {
            var root = tree.GetRoot();
            var made = root.DescendantNodes().OfType<AnonymousObjectCreationExpressionSyntax>().ToList();
            var model = comp.GetSemanticModel(tree);
            foreach (var same in root.DescendantNodes().OfType<BinaryExpressionSyntax>().Where(b => b.IsKind(SyntaxKind.EqualsExpression) || b.IsKind(SyntaxKind.NotEqualsExpression)))
                if (model.GetTypeInfo(same.Left).Type?.IsAnonymousType == true && model.GetTypeInfo(same.Right).Type?.IsAnonymousType == true) _errors.Add(same.GetLocation() + ": unsupported comparison of anonymous objects by identity " + same);
            if (made.Count == 0) continue;
            if (made.Any(m => m.Initializers.Count == 0)) { _errors.Add(tree.FilePath + ": unsupported anonymous object without members"); continue; }
            var names = made.ToDictionary(m => m, m => m.Initializers.Select(i => model.GetDeclaredSymbol(i).Name).ToArray());
            next = next.ReplaceSyntaxTree(tree, tree.WithRootAndOptions(root.ReplaceNodes(made, (old, now) =>
                InvocationExpression(ParseExpression(HomeOf(names[old]) + ".Of" + Shape(names[old])), ArgumentList(SeparatedList(now.Initializers.Select(i => Argument(i.Expression.WithoutTrivia()))))).WithTriviaFrom(old)), tree.Options));
        }
        string HomeOf(string[] names) { Shape(names); return home; }
        if (next == comp || _errors.Count > 0) return comp;
        var makers = string.Concat(shapes.Select(s =>
        {
            var names = s.Key.Split(',');
            var generic = string.Join(", ", names.Select((_, i) => "T" + i));
            return "    public static " + s.Value + "<" + generic + "> Of" + s.Value + "<" + generic + ">(" + string.Join(", ", names.Select((n, i) => "T" + i + " " + Escape(n))) + ") => new " + s.Value + "<" + generic + ">(" + string.Join(", ", names.Select(Escape)) + ");\n";
        }));
        var options = (CSharpParseOptions)comp.SyntaxTrees.First().Options;
        next = next.AddSyntaxTrees(CSharpSyntaxTree.ParseText("static class " + home + " {\n" + makers + "}\n" + text, options, "Anonymous.g.cs", Encoding.UTF8));
        var broken = next.GetDiagnostics().FirstOrDefault(d => d.Severity == DiagnosticSeverity.Error);
        if (broken == null) return next;
        _errors.Add(broken.Location + ": unsupported anonymous type: " + broken.GetMessage());
        return comp;
    }
    static string Escape(string name) => SyntaxFacts.GetKeywordKind(name) == SyntaxKind.None ? name : "@" + name;
}
