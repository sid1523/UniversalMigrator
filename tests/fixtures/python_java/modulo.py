class C:
    def __init__(self): self.x=-7
def main():
    a=[7,-7]
    d={"k":-8}
    c=C()
    print(a[1]%3,d["k"]%3,c.x%4,a[0]%-4)
    a[1]%=3
    c.x%=4
    d["k"]%=5
    print(a[1],c.x,d["k"])
    for v in [-1,-2]: print(v%3,v//3)
main()
