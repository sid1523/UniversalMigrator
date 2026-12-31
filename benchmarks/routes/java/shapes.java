import java.util.List;

interface Shape {
    String name();
    int area();
}

class Rect implements Shape {
    protected final int w;
    protected final int h;

    Rect(int w, int h) {
        this.w = w;
        this.h = h;
    }

    @Override
    public String name() { return "rect"; }

    @Override
    public int area() { return w * h; }
}

class Square extends Rect {
    Square(int side) { super(side, side); }

    @Override
    public String name() { return "square"; }
}

public class Main {
    public static void main(String[] args) {
        List<Shape> shapes = List.of(new Rect(3, 4), new Square(5), new Rect(1, 9));
        int largest = 0;
        for (Shape shape : shapes) {
            System.out.println(shape.name() + " " + shape.area());
            largest = Math.max(largest, shape.area());
        }
        System.out.println("largest " + largest);
    }
}
