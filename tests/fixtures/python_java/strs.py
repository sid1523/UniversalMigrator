def main():
    s="hello"
    print(s[0],s[-1],s[1:3],s[:2]+s[3:],s[::-1],len(s))
    print(s.replace("l","L"),s.upper(),s.find("z"),s.count("l"),s.startswith("he"))
    t=""
    for ch in s: t=ch+t
    print(t,s<"help",s=="hello",ord(s[0]),chr(ord("a")+2))
    print(" x ".strip()+"|","a,b,,c".split(",")[2]=="", "-".join(["p","q"]))
main()
