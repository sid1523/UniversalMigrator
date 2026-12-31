def main():
    for x in [1,0]:
        try:
            y=10//x
        except ZeroDivisionError:
            print("z")
        else:
            print("e",y)
        finally:
            print("f")
main()
