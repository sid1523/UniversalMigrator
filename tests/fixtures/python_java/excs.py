def f(x):
    if x<0: raise ValueError("neg")
    return x
def main():
    for v in [1,-1]:
        try:
            print(f(v))
        except ValueError as e:
            print("err",e)
        finally:
            print("f")
    try:
        a=[1]
        print(a[3])
    except IndexError:
        print("ie")
    try:
        print(1//(len([])))
    except ZeroDivisionError:
        print("zd")
main()
