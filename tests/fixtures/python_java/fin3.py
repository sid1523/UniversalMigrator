def main():
    t=0
    try:
        t+=1
        raise ValueError("a")
    except ValueError:
        t+=10
    finally:
        t+=100
    print(t)
    try:
        try:
            raise ValueError("b")
        finally:
            print("x")
    except ValueError as e:
        print(e)
main()
