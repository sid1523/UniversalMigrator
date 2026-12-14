using System;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Serialization;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

static class RoslynAst
{
    static int Main(string[] args)
    {
        var file = args[0];
        var tree = CSharpSyntaxTree.ParseText(File.ReadAllText(file), path: file);
        var assemblies = ((string)AppContext.GetData("TRUSTED_PLATFORM_ASSEMBLIES")!)
            .Split(Path.PathSeparator)
            .Select(path => MetadataReference.CreateFromFile(path));
        var output = args.Contains("--executable") ||
            tree.GetCompilationUnitRoot().Members.Any(member => member is GlobalStatementSyntax)
            ? OutputKind.ConsoleApplication : OutputKind.DynamicallyLinkedLibrary;
        var compilation = CSharpCompilation.Create("migration_source", new[] { tree }, assemblies,
            new CSharpCompilationOptions(output, checkOverflow: false));
        var diagnostics = compilation.GetDiagnostics();
        var errors = diagnostics.Where(diagnostic => diagnostic.Severity == DiagnosticSeverity.Error).ToArray();
        if (errors.Length != 0)
        {
            foreach (var error in errors.Take(20))
                Console.Error.WriteLine(error);
            return 2;
        }

        var model = compilation.GetSemanticModel(tree);
        var entry = compilation.GetEntryPoint(default);
        var concreteTypes = tree.GetCompilationUnitRoot().Members.OfType<ClassDeclarationSyntax>()
            .Where(_ => args.Contains("--executable"))
            .Select(node => model.GetDeclaredSymbol(node)!).Where(type => !type.IsAbstract)
            .Distinct<INamedTypeSymbol>(SymbolEqualityComparer.Default).Take(65).ToArray();
        var count = 0;

        string Signature(ISymbol symbol) => symbol.ToDisplayString(SymbolDisplayFormat.CSharpErrorMessageFormat);

        IMethodSymbol? Implementation(INamedTypeSymbol concrete, IMethodSymbol method)
        {
            if (method.ContainingType.TypeKind == TypeKind.Interface)
            {
                var implementation = concrete.FindImplementationForInterfaceMember(method) as IMethodSymbol;
                return implementation?.ContainingType.TypeKind == TypeKind.Class
                    ? Implementation(concrete, implementation)
                    : implementation;
            }
            for (INamedTypeSymbol? type = concrete; type != null; type = type.BaseType)
            {
                if (SymbolEqualityComparer.Default.Equals(type, method.ContainingType))
                    return method;
                foreach (var candidate in type.GetMembers(method.Name).OfType<IMethodSymbol>())
                    for (var slot = candidate.OverriddenMethod; slot != null; slot = slot.OverriddenMethod)
                        if (SymbolEqualityComparer.Default.Equals(slot, method))
                            return candidate;
            }
            return null;
        }

        object Visit(SyntaxNode node, int depth)
        {
            if (++count > 100000 || depth > 160)
                throw new InvalidOperationException("Roslyn tree budget exceeded");
            var expression = node as ExpressionSyntax;
            var type = expression == null ? default : model.GetTypeInfo(expression);
            var symbol = model.GetDeclaredSymbol(node) ?? (expression == null ? null : model.GetSymbolInfo(expression).Symbol);
            var constant = expression == null ? default : model.GetConstantValue(expression);
            var namedType = symbol as INamedTypeSymbol;
            var local = symbol as ILocalSymbol;
            var dispatch = node is InvocationExpressionSyntax && symbol is IMethodSymbol call &&
                !call.IsStatic && !call.IsGenericMethod && call.Parameters.Length == 0 && concreteTypes.Length <= 64
                ? concreteTypes.Select(type => (type, method: Implementation(type, call)))
                    .Where(item => item.method != null).ToDictionary(item => Signature(item.type), item => Signature(item.method!))
                : null;
            return new
            {
                kind = node.Kind().ToString(),
                start_utf16 = node.SpanStart,
                end_utf16 = node.Span.End,
                type = type.Type?.ToDisplayString(),
                converted_type = type.ConvertedType?.ToDisplayString(),
                literal = constant.HasValue ? constant.Value : null,
                has_directives = node.ContainsDirectives,
                name = symbol?.Name,
                binding_kind = symbol?.Kind.ToString(),
                local_type = local?.Type.ToDisplayString(),
                local_id = local?.Locations.FirstOrDefault()?.SourceSpan.Start,
                declared_type = namedType == null ? null : Signature(namedType),
                base_type = namedType?.BaseType?.ToDisplayString(),
                interfaces = namedType?.Interfaces.Select(Signature).ToArray(),
                instance_method = symbol is IMethodSymbol instance && !instance.IsStatic,
                abstract_method = symbol is IMethodSymbol abstractMethod && abstractMethod.IsAbstract,
                dispatch,
                is_entry = entry != null && SymbolEqualityComparer.Default.Equals(entry, symbol),
                console_print = symbol is IMethodSymbol method && method.IsStatic &&
                    method.ContainingType.ToDisplayString() == "System.Console" &&
                    method.Name is "Write" or "WriteLine" &&
                    method.Parameters.All(parameter => parameter.Type.SpecialType is
                        SpecialType.System_Int32 or SpecialType.System_Int64 or SpecialType.System_Boolean),
                signature = symbol?.ToDisplayString(SymbolDisplayFormat.CSharpErrorMessageFormat),
                children = node.ChildNodes().Select(child => Visit(child, depth + 1)).ToArray()
            };
        }

        try
        {
            Console.WriteLine(JsonSerializer.Serialize(Visit(tree.GetRoot(), 0), new JsonSerializerOptions {
                MaxDepth = 512,
                NumberHandling = JsonNumberHandling.AllowNamedFloatingPointLiterals
            }));
            return 0;
        }
        catch (InvalidOperationException error)
        {
            Console.Error.WriteLine(error.Message);
            return 2;
        }
    }
}
