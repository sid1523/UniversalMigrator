class Shape:
    def name(self) -> str:
        return "shape"

    def area(self) -> int:
        raise NotImplementedError


class Rect(Shape):
    def __init__(self, w: int, h: int) -> None:
        self.w = w
        self.h = h

    def name(self) -> str:
        return "rect"

    def area(self) -> int:
        return self.w * self.h


class Square(Rect):
    def __init__(self, side: int) -> None:
        super().__init__(side, side)

    def name(self) -> str:
        return "square"


def main() -> None:
    shapes: list[Shape] = [Rect(3, 4), Square(5), Rect(1, 9)]
    for shape in shapes:
        print(shape.name(), shape.area())
    print("largest", max(s.area() for s in shapes))


if __name__ == "__main__":
    main()
