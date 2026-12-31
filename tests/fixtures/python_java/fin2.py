def g(x):
    try:
        if x: raise IndexError("i")
        print("b")
    except ValueError:
        print("no")
    finally:
        print("fin")
def main():
    g(False)
    try:
        g(True)
    except IndexError:
        print("outer")
main()
