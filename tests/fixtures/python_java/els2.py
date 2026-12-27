def f(x):
    try:
        y=10//x
    except ZeroDivisionError:
        return -1
    else:
        if y==5: raise ZeroDivisionError("else")
        return y
def main():
    print(f(0),f(1))
    try:
        print(f(2))
    except ZeroDivisionError:
        print("right")
main()
