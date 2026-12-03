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
        var output = tree.GetCompilationUnitRoot().Members.Any(member => member is GlobalStatementSyntax)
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
        var count = 0;

        object Visit(SyntaxNode node, int depth)
        {
            if (++count > 100000 || depth > 160)
                throw new InvalidOperationException("Roslyn tree budget exceeded");
            var expression = node as ExpressionSyntax;
            var type = expression == null ? default : model.GetTypeInfo(expression);
            var symbol = model.GetDeclaredSymbol(node) ?? (expression == null ? null : model.GetSymbolInfo(expression).Symbol);
            var constant = expression == null ? default : model.GetConstantValue(expression);
            return new
            {
                kind = node.Kind().ToString(),
                start_utf16 = node.SpanStart,
                end_utf16 = node.Span.End,
                type = type.Type?.ToDisplayString(),
                converted_type = type.ConvertedType?.ToDisplayString(),
                literal = constant.HasValue ? constant.Value : null,
                name = symbol?.Name,
                binding_kind = symbol?.Kind.ToString(),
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
