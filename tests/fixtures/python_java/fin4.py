def main():
    try:
        try:
            raise ValueError("a")
        except ValueError:
            raise IndexError("z")
        finally:
            print("f")
    except IndexError:
        print("got")
main()
