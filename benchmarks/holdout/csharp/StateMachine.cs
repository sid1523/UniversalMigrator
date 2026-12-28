using System;
using System.Collections.Generic;

enum TokKind { Number, Plus, Minus, Star, Slash, LParen, RParen, End }

class Token
{
    public TokKind Kind;
    public long Value;
    public Token(TokKind k, long v) { Kind = k; Value = v; }
}

class ExprEvaluator
{
    private readonly List<Token> _tokens;
    private int _pos = 0;

    public ExprEvaluator(string expr)
    {
        _tokens = Lex(expr);
    }

    private static List<Token> Lex(string s)
    {
        var list = new List<Token>();
        int i = 0;
        while (i < s.Length)
        {
            char c = s[i];
            if (c == ' ' || c == '\t') { i++; continue; }
            if (c >= '0' && c <= '9')
            {
                long n = 0;
                while (i < s.Length && s[i] >= '0' && s[i] <= '9')
                {
                    n = n * 10 + (s[i] - '0');
                    i++;
                }
                list.Add(new Token(TokKind.Number, n));
                continue;
            }
            switch (c)
            {
                case '+': list.Add(new Token(TokKind.Plus, 0)); break;
                case '-': list.Add(new Token(TokKind.Minus, 0)); break;
                case '*': list.Add(new Token(TokKind.Star, 0)); break;
                case '/': list.Add(new Token(TokKind.Slash, 0)); break;
                case '(': list.Add(new Token(TokKind.LParen, 0)); break;
                case ')': list.Add(new Token(TokKind.RParen, 0)); break;
                default: throw new InvalidOperationException("bad char: " + c);
            }
            i++;
        }
        list.Add(new Token(TokKind.End, 0));
        return list;
    }

    private Token Peek() { return _tokens[_pos]; }
    private Token Take() { return _tokens[_pos++]; }

    public long ParseExpr()
    {
        long left = ParseTerm();
        while (Peek().Kind == TokKind.Plus || Peek().Kind == TokKind.Minus)
        {
            TokKind op = Take().Kind;
            long right = ParseTerm();
            left = op == TokKind.Plus ? left + right : left - right;
        }
        return left;
    }

    private long ParseTerm()
    {
        long left = ParseFactor();
        while (Peek().Kind == TokKind.Star || Peek().Kind == TokKind.Slash)
        {
            TokKind op = Take().Kind;
            long right = ParseFactor();
            left = op == TokKind.Star ? left * right : left / right;
        }
        return left;
    }

    private long ParseFactor()
    {
        if (Peek().Kind == TokKind.Minus)
        {
            Take();
            return -ParseFactor();
        }
        if (Peek().Kind == TokKind.LParen)
        {
            Take();
            long inner = ParseExpr();
            if (Take().Kind != TokKind.RParen) throw new InvalidOperationException("missing )");
            return inner;
        }
        Token t = Take();
        if (t.Kind != TokKind.Number) throw new InvalidOperationException("expected number");
        return t.Value;
    }

    static void Main()
    {
        string[] exprs = new string[] {
            "2 + 3 * 4",
            "(2 + 3) * (10 - 4) / 5",
            "-7 + 12 * (3 - 1)"
        };
        foreach (string e in exprs)
        {
            Console.WriteLine(e + " = " + new ExprEvaluator(e).ParseExpr());
        }
    }
}
