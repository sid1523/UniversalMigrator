def f(x):
    try:
        if x==0: raise ValueError("v")
        if x==1: return 10
        if x==2: raise KeyError("k")
        print("body")
    except ValueError as e:
        print("h",e)
        if x==0: return 5
    finally:
        print("fin",x)
    return 1
def main():
    for i in [0,1,3]: print(f(i))
main()
