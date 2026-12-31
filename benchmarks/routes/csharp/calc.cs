using System;

class Parser
{
    private readonly string text;
    private int pos;

    public Parser(string text) { this.text = text; }

    private char Peek() => pos < text.Length ? text[pos] : '\0';

    private int Factor()
    {
        if (Peek() == '(')
        {
            pos++;
            int inner = Expression();
            pos++;
            return inner;
        }
        int value = 0;
        while (char.IsDigit(Peek()))
        {
            value = value * 10 + (Peek() - '0');
            pos++;
        }
        return value;
    }

    private int Term()
    {
        int value = Factor();
        while (Peek() == '*')
        {
            pos++;
            value *= Factor();
        }
        return value;
    }

    public int Expression()
    {
        int value = Term();
        while (Peek() == '+' || Peek() == '-')
        {
            char op = Peek();
            pos++;
            int right = Term();
            value = op == '+' ? value + right : value - right;
        }
        return value;
    }
}

class Program
{
    static void Main()
    {
        foreach (var source in new[] { "1+2*3", "(1+2)*3", "10-4-3", "2*(3+4)*5" })
            Console.WriteLine($"{source} = {new Parser(source).Expression()}");
    }
}
