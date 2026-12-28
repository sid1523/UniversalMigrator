using System;
using System.Collections.Generic;

class CliFlagParser
{
    public Dictionary<string, string> Options = new Dictionary<string, string>();
    public HashSet<string> Flags = new HashSet<string>();
    public List<string> Positionals = new List<string>();

    public void Parse(string[] args)
    {
        bool endOfFlags = false;
        for (int i = 0; i < args.Length; i++)
        {
            string a = args[i];
            if (endOfFlags || a == "-" || !a.StartsWith("-"))
            {
                Positionals.Add(a);
                continue;
            }
            if (a == "--")
            {
                endOfFlags = true;
                continue;
            }
            if (a.StartsWith("--"))
            {
                int eq = a.IndexOf('=');
                if (eq > 2)
                {
                    Options[a.Substring(2, eq - 2)] = a.Substring(eq + 1);
                }
                else
                {
                    string key = a.Substring(2);
                    if (i + 1 < args.Length && !args[i + 1].StartsWith("-"))
                    {
                        Options[key] = args[++i];
                    }
                    else
                    {
                        Flags.Add(key);
                    }
                }
            }
            else
            {
                for (int j = 1; j < a.Length; j++)
                {
                    Flags.Add(a[j].ToString());
                }
            }
        }
    }

    static void Main()
    {
        string[] argv = new string[] {
            "-vx", "--output=dist", "--threads", "4", "--dry-run", "build", "--", "--literal", "-z"
        };
        var parser = new CliFlagParser();
        parser.Parse(argv);
        Console.WriteLine("output=" + parser.Options["output"]);
        Console.WriteLine("threads=" + parser.Options["threads"]);
        Console.WriteLine("v=" + parser.Flags.Contains("v") + " x=" + parser.Flags.Contains("x") + " dry=" + parser.Flags.Contains("dry-run"));
        Console.WriteLine("pos=" + string.Join(",", parser.Positionals));
    }
}
