using System;

class GlobMatcher
{
    static bool MatchCharClass(string pat, ref int pi, char ch)
    {
        pi++;
        bool negate = false;
        if (pi < pat.Length && (pat[pi] == '!' || pat[pi] == '^'))
        {
            negate = true;
            pi++;
        }
        bool matched = false;
        while (pi < pat.Length && pat[pi] != ']')
        {
            char start = pat[pi++];
            if (pi + 1 < pat.Length && pat[pi] == '-' && pat[pi + 1] != ']')
            {
                pi++;
                char end = pat[pi++];
                if (ch >= start && ch <= end) matched = true;
            }
            else if (ch == start)
            {
                matched = true;
            }
        }
        if (pi < pat.Length && pat[pi] == ']') pi++;
        return negate ? !matched : matched;
    }

    public static bool IsMatch(string pattern, string text)
    {
        int pi = 0, ti = 0;
        int starIdx = -1, matchIdx = 0;
        while (ti < text.Length)
        {
            if (pi < pattern.Length && pattern[pi] == '\\' && pi + 1 < pattern.Length)
            {
                if (pattern[pi + 1] == text[ti]) { pi += 2; ti++; continue; }
            }
            else if (pi < pattern.Length && pattern[pi] == '?')
            {
                pi++; ti++; continue;
            }
            else if (pi < pattern.Length && pattern[pi] == '*')
            {
                starIdx = pi++; matchIdx = ti; continue;
            }
            else if (pi < pattern.Length && pattern[pi] == '[')
            {
                int saved = pi;
                if (MatchCharClass(pattern, ref saved, text[ti])) { pi = saved; ti++; continue; }
            }
            else if (pi < pattern.Length && pattern[pi] == text[ti])
            {
                pi++; ti++; continue;
            }
            if (starIdx != -1)
            {
                pi = starIdx + 1;
                ti = ++matchIdx;
            }
            else
            {
                return false;
            }
        }
        while (pi < pattern.Length && pattern[pi] == '*') pi++;
        return pi == pattern.Length;
    }

    static void Main()
    {
        string[] pats = { "*.cs", "file_[0-9].txt", "a?[!0-9]z", "foo\\*bar", "*test*" };
        string[] txts = { "Program.cs", "file_7.txt", "axaz", "foo*bar", "my_test_case" };
        for (int i = 0; i < pats.Length; i++)
        {
            Console.WriteLine(i + ":" + IsMatch(pats[i], txts[i]) + ":" + IsMatch(pats[i], "nope"));
        }
    }
}
