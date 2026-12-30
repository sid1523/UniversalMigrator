using System;
using System.Collections.Generic;
using System.Linq;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using static Microsoft.CodeAnalysis.CSharp.SyntaxFactory;

// An async method hands its body to CsRuntime.CsTask, which runs it until the first await that has to wait and then
// returns to the caller. The body itself stays as it is written, whatever is around an await.
static partial class CSharpJavaTranslator
{
    const string TasksName = "global::" + LoweredSpace + ".Tasks.";

    static CSharpCompilation LowerAsync(CSharpCompilation comp)
    {
        var entry = comp.GetEntryPoint(default);
        if (entry != null && entry.IsImplicitlyDeclared && entry.Name.StartsWith("<Main>") && !entry.ContainingType.IsImplicitlyDeclared)   // what the compiler makes around ``async Task Main``
            entry = entry.ContainingType.GetMembers("Main").OfType<IMethodSymbol>().FirstOrDefault();
        return Rewrite(comp, "async", (model, root) => root.DescendantNodes().Any(n => IsTaskCode(n)) ? new AsyncRewriter(model, entry).Visit(root) : root,
            comp.SyntaxTrees.Any(t => t.FilePath == LoweredSpace + ".g.cs") ? null : LoweredTypes);
    }

    static bool IsTaskCode(SyntaxNode n) => n is AwaitExpressionSyntax || n is IdentifierNameSyntax id && (id.Identifier.ValueText == "Task" || id.Identifier.ValueText == "ValueTask")
        || n.ChildTokens().Any(t => t.IsKind(SyntaxKind.AsyncKeyword)) || n is GenericNameSyntax g && (g.Identifier.ValueText == "Task" || g.Identifier.ValueText == "ValueTask");

    static bool IsTask(ITypeSymbol t) => t is INamedTypeSymbol n && (n.Name == "Task" || n.Name == "ValueTask") && n.ContainingNamespace?.ToDisplayString() == "System.Threading.Tasks";
    static ITypeSymbol TaskResult(ITypeSymbol t) => ((INamedTypeSymbol)t).TypeArguments.FirstOrDefault();

    sealed class AsyncRewriter : CSharpSyntaxRewriter
    {
        readonly SemanticModel _of;
        readonly IMethodSymbol _entry;
        public AsyncRewriter(SemanticModel model, IMethodSymbol entry) { _of = model; _entry = entry; }

        SyntaxNode Refused(SyntaxNode at, string what) { _errors.Add(at.GetLocation() + ": unsupported " + what); return at; }
        static string Written(ITypeSymbol type) => type.ToDisplayString(SymbolDisplayFormat.FullyQualifiedFormat);
        static ExpressionSyntax Call(string name, ITypeSymbol of, params ExpressionSyntax[] args)
            => InvocationExpression(ParseExpression(TasksName + name + (of == null ? "" : "<" + Written(of) + ">")), ArgumentList(SeparatedList(args.Select(Argument))));
        static ExpressionSyntax Runs(CSharpSyntaxNode body) => ParenthesizedLambdaExpression(body);
        static bool Awaits(SyntaxNode body) => Own(body).Any(n => n is AwaitExpressionSyntax || n is CommonForEachStatementSyntax f && !f.AwaitKeyword.IsKind(SyntaxKind.None));

        /// <summary>The body of an async method as one that returns its task.</summary>
        BlockSyntax Body(SyntaxNode at, IMethodSymbol method, SyntaxNode old, BlockSyntax block, ExpressionSyntax value)
        {
            if (!IsTask(method.ReturnType)) { Refused(at, method.ReturnsVoid ? "async void " + method.Name : "async method that returns " + method.ReturnType); return block ?? Block(); }
            if (!method.IsStatic && method.ContainingType?.TypeKind == TypeKind.Struct) Refused(at, "async method of the struct " + method.ContainingType.Name);
            if (OwnYields(old).Any()) Refused(at, "async iterator " + method.Name);
            var result = TaskResult(method.ReturnType);
            var body = block ?? Block(result == null && !(value is ThrowExpressionSyntax) ? ExpressionStatement(value) : value is ThrowExpressionSyntax t ? ThrowStatement(t.Expression) : (StatementSyntax)ReturnStatement(value.WithLeadingTrivia(Space)));
            return Block(ReturnStatement(Call((Awaits(old) ? "Async" : "Now") + (method.ReturnType.Name == "ValueTask" ? "Value" : "") + (result == null ? "" : "Of"), result, Runs(body))).NormalizeWhitespace());
        }
        static SyntaxTokenList Without(SyntaxTokenList all) => TokenList(all.Where(t => !t.IsKind(SyntaxKind.AsyncKeyword)));

        public override SyntaxNode VisitMethodDeclaration(MethodDeclarationSyntax node)
        {
            var symbol = _of.GetDeclaredSymbol(node);
            var made = (MethodDeclarationSyntax)base.VisitMethodDeclaration(node);
            var old = (SyntaxNode)node.Body ?? node.ExpressionBody?.Expression;
            if (symbol.IsAsync)
                made = made.WithModifiers(Without(made.Modifiers)).WithBody(Body(node, symbol, old, made.Body, made.ExpressionBody?.Expression)).WithExpressionBody(null).WithSemicolonToken(default);
            if (_entry == null || !IsTask(symbol.ReturnType) || !SymbolEqualityComparer.Default.Equals(symbol, _entry)) return made;
            var result = TaskResult(symbol.ReturnType);
            var start = Call(result == null ? "Main" : "MainOf", result, Runs((CSharpSyntaxNode)made.Body ?? made.ExpressionBody.Expression));
            return made.WithReturnType(PredefinedType(Token(result == null ? SyntaxKind.VoidKeyword : SyntaxKind.IntKeyword)).WithTrailingTrivia(Space)).WithExpressionBody(null).WithSemicolonToken(default)
                .WithBody(Block(result == null ? ExpressionStatement(start) : (StatementSyntax)ReturnStatement(start)).NormalizeWhitespace());
        }

        public override SyntaxNode VisitCompilationUnit(CompilationUnitSyntax node)
        {
            var made = (CompilationUnitSyntax)base.VisitCompilationUnit(node);
            var globals = node.Members.OfType<GlobalStatementSyntax>().ToList();
            if (!globals.Any(g => g.Statement is LocalFunctionStatementSyntax ? false : Awaits(g))) return made;
            if (globals.Any(g => Own(g).OfType<ReturnStatementSyntax>().Any(r => r.Expression != null))) { Refused(globals[0], "exit code of top-level statements with await"); return made; }
            var statements = made.Members.OfType<GlobalStatementSyntax>().Select(g => g.Statement);
            var main = GlobalStatement(ExpressionStatement(Call("Main", null, Runs(Block(ReturnStatement(Call("Async", null, Runs(Block(statements)))).NormalizeWhitespace())))));
            return made.WithMembers(List(made.Members.Where(m => !(m is GlobalStatementSyntax)).Prepend(main)));
        }

        public override SyntaxNode VisitLocalFunctionStatement(LocalFunctionStatementSyntax node)
        {
            var made = (LocalFunctionStatementSyntax)base.VisitLocalFunctionStatement(node);
            var symbol = (IMethodSymbol)_of.GetDeclaredSymbol(node);
            if (!symbol.IsAsync) return made;
            return made.WithModifiers(Without(made.Modifiers)).WithExpressionBody(null).WithSemicolonToken(default)
                .WithBody(Body(node, symbol, (SyntaxNode)node.Body ?? node.ExpressionBody.Expression, made.Body, made.ExpressionBody?.Expression));
        }

        // A parameter of a lambda that its body changes: the body is a lambda of its own now, and changes a copy.
        readonly HashSet<SyntaxNode> _copied = new HashSet<SyntaxNode>();
        static ParameterSyntax Given(ParameterSyntax p) => p.WithIdentifier(Identifier(p.Identifier.ValueText + "_given").WithTriviaFrom(p.Identifier));
        List<StatementSyntax> Copied(SyntaxNode lambda, IEnumerable<ParameterSyntax> all)
        {
            var made = new List<StatementSyntax>();
            foreach (var p in all)
            {
                var symbol = _of.GetDeclaredSymbol(p) as IParameterSymbol;
                if (symbol == null || symbol.IsDiscard || !Changes(lambda, symbol)) continue;
                if (lambda.DescendantTokens().Any(t => t.ValueText == p.Identifier.ValueText + "_given")) { Refused(p, "parameter " + p + " of an async lambda"); continue; }
                _copied.Add(p);
                made.Add(ParseStatement(Written(symbol.Type) + " " + p.Identifier.Text + " = " + p.Identifier.ValueText + "_given;"));
            }
            return made;
        }
        bool Changes(SyntaxNode within, ISymbol v) => within.DescendantNodes().OfType<IdentifierNameSyntax>().Any(u =>
            u.Identifier.ValueText == v.Name && SymbolEqualityComparer.Default.Equals(_of.GetSymbolInfo(u).Symbol, v)
            && (u.Parent is AssignmentExpressionSyntax a && a.Left == u || u.Parent is PostfixUnaryExpressionSyntax || u.Parent is PrefixUnaryExpressionSyntax || u.Parent is ArgumentSyntax by && !by.RefKindKeyword.IsKind(SyntaxKind.None)));

        public override SyntaxNode VisitSimpleLambdaExpression(SimpleLambdaExpressionSyntax node)
        {
            var own = node.AsyncKeyword.IsKind(SyntaxKind.None) ? null : Copied(node, new[] { node.Parameter });
            var made = (SimpleLambdaExpressionSyntax)base.VisitSimpleLambdaExpression(node);
            if (own == null) return made;
            if (own.Count > 0) made = made.WithParameter(Given(made.Parameter));
            var body = Function(node, made);
            return made.WithModifiers(Without(made.Modifiers)).WithExpressionBody(null).WithBlock(body.WithStatements(body.Statements.InsertRange(0, own))).WithLeadingTrivia(node.GetLeadingTrivia());
        }
        public override SyntaxNode VisitParenthesizedLambdaExpression(ParenthesizedLambdaExpressionSyntax node)
        {
            var own = node.AsyncKeyword.IsKind(SyntaxKind.None) ? null : Copied(node, node.ParameterList.Parameters);
            var made = (ParenthesizedLambdaExpressionSyntax)base.VisitParenthesizedLambdaExpression(node);
            if (own == null) return made;
            if (own.Count > 0) made = made.WithParameterList(made.ParameterList.WithParameters(SeparatedList(made.ParameterList.Parameters.Select((p, i) => _copied.Contains(node.ParameterList.Parameters[i]) ? Given(p) : p))));
            var body = Function(node, made);
            return made.WithModifiers(Without(made.Modifiers)).WithExpressionBody(null).WithBlock(body.WithStatements(body.Statements.InsertRange(0, own))).WithLeadingTrivia(node.GetLeadingTrivia());
        }
        public override SyntaxNode VisitAnonymousMethodExpression(AnonymousMethodExpressionSyntax node)
        {
            var made = (AnonymousMethodExpressionSyntax)base.VisitAnonymousMethodExpression(node);
            return node.AsyncKeyword.IsKind(SyntaxKind.None) ? made : made.WithModifiers(Without(made.Modifiers)).WithBlock(Function(node, made)).WithLeadingTrivia(node.GetLeadingTrivia());
        }
        BlockSyntax Function(AnonymousFunctionExpressionSyntax node, AnonymousFunctionExpressionSyntax made) => Body(node, (IMethodSymbol)_of.GetSymbolInfo(node).Symbol, node.Body, made.Block, made.ExpressionBody);

        public override SyntaxNode VisitAwaitExpression(AwaitExpressionSyntax node)
        {
            var on = node.Expression;
            while (on is ParenthesizedExpressionSyntax p) on = p.Expression;
            if (on is InvocationExpressionSyntax call && call.Expression is MemberAccessExpressionSyntax member && _of.GetSymbolInfo(call).Symbol is IMethodSymbol named)
            {
                if (named.Name == "ConfigureAwait" && IsTask(named.ContainingType)) on = member.Expression;   // a console program has no context to go back to
                else if (named.Name == "Yield" && IsTask(named.ContainingType)) return Call("Yielded", null).WithTriviaFrom(node);
            }
            var type = _of.GetTypeInfo(on).Type;
            if (!IsTask(type)) return Refused(node, "await of " + type);
            var result = TaskResult(type);
            return Call(result == null ? "Await" : "AwaitOf", result, ((ExpressionSyntax)Visit(on)).WithoutTrivia()).WithTriviaFrom(node);
        }

        public override SyntaxNode VisitInvocationExpression(InvocationExpressionSyntax node)
        {
            var symbol = _of.GetSymbolInfo(node).Symbol as IMethodSymbol;
            var member = node.Expression as MemberAccessExpressionSyntax;
            if (member == null || symbol == null) return base.VisitInvocationExpression(node);
            if (symbol.Name == "GetResult" && member.Expression is InvocationExpressionSyntax awaiter && awaiter.Expression is MemberAccessExpressionSyntax from
                && _of.GetSymbolInfo(awaiter).Symbol is IMethodSymbol get && get.Name == "GetAwaiter")
            {
                var on = from.Expression;
                if (on is InvocationExpressionSyntax c && c.Expression is MemberAccessExpressionSyntax cm && _of.GetSymbolInfo(c).Symbol is IMethodSymbol cs && cs.Name == "ConfigureAwait" && IsTask(cs.ContainingType)) on = cm.Expression;
                if (IsTask(_of.GetTypeInfo(on).Type))
                    return Call(symbol.ReturnsVoid ? "Blocked" : "BlockedOf", symbol.ReturnsVoid ? null : symbol.ReturnType, ((ExpressionSyntax)Visit(on)).WithoutTrivia()).WithTriviaFrom(node);
            }
            if (!symbol.IsStatic || !IsTask(symbol.ContainingType) || !new[] { "WhenAll", "WhenAny", "WaitAll", "WaitAny" }.Contains(symbol.Name)) return base.VisitInvocationExpression(node);
            var given = node.ArgumentList.Arguments;
            var parameter = symbol.Parameters[0];
            var element = parameter.Type is IArrayTypeSymbol array ? array.ElementType : (parameter.Type as INamedTypeSymbol)?.TypeArguments.FirstOrDefault();
            if (symbol.Parameters.Length == 2 && symbol.Parameters.All(p => IsTask(p.Type))) element = parameter.Type;   // WhenAny(a, b)
            else if (symbol.Parameters.Length != 1) element = null;
            if (element == null) return Refused(node, symbol.Name + " with " + symbol.Parameters.Last().Type);
            var whole = given.Count == 1 && parameter.IsParams && _of.GetTypeInfo(given[0].Expression).Type is IArrayTypeSymbol || !parameter.IsParams && symbol.Parameters.Length == 1;
            var all = whole ? ((ExpressionSyntax)Visit(given[0].Expression)).WithoutTrivia()
                : ObjectCreationExpression(ParseTypeName("global::System.Collections.Generic.List<" + Written(element) + ">")).WithNewKeyword(Token(SyntaxKind.NewKeyword).WithTrailingTrivia(Space))
                    .WithInitializer(InitializerExpression(SyntaxKind.CollectionInitializerExpression, SeparatedList(given.Select(g => ((ExpressionSyntax)Visit(g.Expression)).WithoutTrivia()))));
            var typed = symbol.TypeArguments.FirstOrDefault();
            return Call(symbol.Name + (typed == null ? "" : "Of"), typed, all).WithTriviaFrom(node);
        }

        public override SyntaxNode VisitForEachStatement(ForEachStatementSyntax node) => node.AwaitKeyword.IsKind(SyntaxKind.None) ? base.VisitForEachStatement(node) : Refused(node, "await foreach");
        public override SyntaxNode VisitUsingStatement(UsingStatementSyntax node) => node.AwaitKeyword.IsKind(SyntaxKind.None) ? base.VisitUsingStatement(node) : Refused(node, "await using");
        public override SyntaxNode VisitLocalDeclarationStatement(LocalDeclarationStatementSyntax node) => node.AwaitKeyword.IsKind(SyntaxKind.None) ? base.VisitLocalDeclarationStatement(node) : Refused(node, "await using");
        public override SyntaxNode VisitIdentifierName(IdentifierNameSyntax node) => _of.GetSymbolInfo(node).Symbol is IParameterSymbol ? node : Marked(node, Meaning, Meant(_of, node));
    }

    // ---- Task, CancellationToken and their kind in CsRuntime: the same members under the same names ------------------

    static readonly Dictionary<string, string[]> TaskMembers = new Dictionary<string, string[]>
    {
        ["System.Threading.Tasks.Task"] = new[] { "Delay", "FromResult", "FromException", "FromCanceled", "Run", "Wait", "CompletedTask", "IsCompleted", "IsFaulted", "IsCanceled", "IsCompletedSuccessfully", "Exception" },
        ["System.Threading.Tasks.Task<TResult>"] = new[] { "Result" },
        ["System.Threading.Tasks.ValueTask"] = new[] { "CompletedTask", "FromResult", "FromException", "IsCompleted", "IsFaulted", "IsCanceled", "IsCompletedSuccessfully", "AsTask" },
        ["System.Threading.Tasks.ValueTask<TResult>"] = new[] { "Result", "IsCompleted", "IsFaulted", "IsCanceled", "IsCompletedSuccessfully", "AsTask" },
        ["System.Threading.Tasks.TaskCompletionSource"] = new[] { "Task", "SetResult", "TrySetResult", "SetException", "TrySetException", "SetCanceled", "TrySetCanceled" },
        ["System.Threading.Tasks.TaskCompletionSource<TResult>"] = new[] { "Task", "SetResult", "TrySetResult", "SetException", "TrySetException", "SetCanceled", "TrySetCanceled" },
        ["System.Threading.CancellationTokenSource"] = new[] { "Token", "IsCancellationRequested", "Cancel", "CancelAfter", "Dispose", "CreateLinkedTokenSource" },
        ["System.Threading.CancellationToken"] = new[] { "None", "IsCancellationRequested", "CanBeCanceled", "ThrowIfCancellationRequested", "Register" },
        ["System.Threading.CancellationTokenRegistration"] = new[] { "Dispose" },
        ["System.Diagnostics.Stopwatch"] = new[] { "StartNew", "Start", "Stop", "Reset", "Restart", "IsRunning", "ElapsedMilliseconds", "Elapsed" },
        ["System.Threading.SemaphoreSlim"] = new[] { "WaitAsync", "Wait", "Release", "CurrentCount", "Dispose" },
    };
    static int _refused;
    static string TaskOwner(ISymbol member) => member?.ContainingType?.ConstructedFrom.ToDisplayString() is string owner && TaskMembers.TryGetValue(owner, out var known) && known.Contains(member.Name) ? owner : null;

    static string TaskType(INamedTypeSymbol t)
    {
        var full = t.ConstructedFrom.ToDisplayString();
        if (!TaskMembers.ContainsKey(full)) return null;
        var name = IsTask(t) ? "Task" : t.Name;
        return "CsRuntime.Cs" + name + (t.TypeArguments.Length == 0 ? "" : "Of<" + JavaType(t.TypeArguments[0], true) + ">");
    }

    static string NewTaskSource(INamedTypeSymbol type, BaseObjectCreationExpressionSyntax made)
    {
        if (type != null && IsTask(type) && type.Name == "ValueTask" && made.ArgumentList?.Arguments.Count == 1)
        {
            var given = made.ArgumentList.Arguments[0].Expression;
            var result = TaskResult(type);
            return IsTask(_model.GetTypeInfo(given).Type) ? EmitExpr(given) : result == null ? Refuse(made, "" + made) : "CsRuntime.CsTask.<" + JavaType(result, true) + ">FromResultOf(" + EmitExprForType(given, result) + ")";
        }
        if (type != null && IsTask(type)) return Refuse(made, "" + made);
        if (type?.Name != "TaskCompletionSource" || !(made.ArgumentList?.Arguments.Count > 0)) return null;
        return _model.GetSymbolInfo(made.ArgumentList.Arguments[0].Expression).Symbol?.Name == "RunContinuationsAsynchronously" ? "new " + JavaType(type) + "(true)" : Refuse(made, "" + made);
    }

    static string EmitLoweredTask(IMethodSymbol sym, List<string> args)
    {
        var of = sym.TypeArguments.FirstOrDefault();
        if (sym.Name == "WhenAllOf") return "CsRuntime.CsTask.WhenAllOf(" + args[0] + ", _all -> " + ToArray("_all", of) + ")";
        return "CsRuntime.CsTask." + (of == null ? "" : "<" + JavaType(of, true) + ">") + sym.Name.Replace("Value", "") + "(" + string.Join(", ", args) + ")";
    }

    static string EmitTaskCall(InvocationExpressionSyntax inv, IMethodSymbol sym)
    {
        if (sym.Name == "ContinueWith" && IsTask(sym.ContainingType) && sym.Parameters.Length == 1 && inv.Expression is MemberAccessExpressionSyntax before)
        {
            var next = (INamedTypeSymbol)sym.Parameters[0].Type;
            var task = JavaType(next.TypeArguments[0]);
            var result = next.DelegateInvokeMethod.ReturnsVoid ? null : next.DelegateInvokeMethod.ReturnType;
            return "CsRuntime.CsTask.Continue" + (result == null ? "" : "Of") + "(" + EmitExpr(before.Expression) + ", (" + (result == null ? "Consumer<" + task + ">" : "Function<" + task + ", " + JavaType(result, true) + ">") + ")" + EmitExprForType(inv.ArgumentList.Arguments[0].Expression, next) + ")";
        }
        if (TaskOwner(sym) == null) return null;
        var given = inv.ArgumentList.Arguments;
        if (given.Any(a => a.NameColon != null) || given.Count != sym.Parameters.Length || sym.Parameters.Any(p => p.IsParams)) return null;
        var kinds = sym.Parameters.Select(p => p.Type.ToDisplayString()).ToList();
        if (kinds.Any(k => k == "object" || k.Contains("TimeProvider") || k.Contains("TaskCreationOptions"))) return null;
        var on = sym.IsStatic ? "CsRuntime.Cs" + (IsTask(sym.ContainingType) ? "Task" : sym.ContainingType.Name) : inv.Expression is MemberAccessExpressionSyntax ma ? EmitExpr(ma.Expression) : inv.Expression is MemberBindingExpressionSyntax ? _caVar : null;
        if (on == null || sym.Name == "Wait" && kinds.Count > 0 || sym.Name == "Register" && kinds[0] != "System.Action") return null;
        if (sym.Name.EndsWith("SetException") && kinds[0] != "System.Exception" || sym.Name.EndsWith("SetCanceled") && kinds.Count > 0 || sym.Name == "WaitAsync" && kinds.Count > 0 && kinds[0] != "System.Threading.CancellationToken") return null;
        var args = given.Select((a, i) => EmitExprForType(a.Expression, sym.Parameters[i].Type)).ToList();
        var name = sym.Name;
        if (name == "Run") name += (((INamedTypeSymbol)sym.Parameters[0].Type).DelegateInvokeMethod is IMethodSymbol run && !run.ReturnsVoid ? IsTask(run.ReturnType) ? "Task" : "" : "") + (sym.TypeArguments.Length > 0 ? "Of" : "");
        else if (name == "Wait") name = "Join";
        else if (sym.IsGenericMethod) name += "Of";
        return on + "." + (sym.TypeArguments.Length > 0 ? "<" + JavaType(sym.TypeArguments[0], true) + ">" : "") + name + "(" + string.Join(", ", args) + ")";
    }

    /// <summary>``Interlocked.Increment(ref x)`` and Add: the update, alone among all of these.</summary>
    static string EmitInterlocked(InvocationExpressionSyntax inv, IMethodSymbol sym)
    {
        var at = inv.ArgumentList.Arguments;
        var kind = sym.Parameters[0].Type.SpecialType;
        if (kind != SpecialType.System_Int32 && kind != SpecialType.System_Int64 || _model.GetSymbolInfo(at[0].Expression).Symbol is IPropertySymbol) return null;
        var place = EmitExpr(at[0].Expression);
        if (sym.Name == "Increment" || sym.Name == "Decrement") return "CsRuntime.<" + JavaType(sym.ReturnType, true) + ">atomic(() -> " + (sym.Name == "Increment" ? "++" : "--") + place + ")";
        if (sym.Name == "Add" && (IsRepeatable(at[1].Expression) || _model.GetConstantValue(at[1].Expression).HasValue)) return "CsRuntime.<" + JavaType(sym.ReturnType, true) + ">atomic(() -> " + place + " += " + EmitExprForType(at[1].Expression, sym.Parameters[1].Type) + ")";
        return null;
    }
}
