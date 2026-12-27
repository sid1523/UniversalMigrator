def eval_rpn(expr: str) -> int:
    stack: list[int] = []
    for tok in expr.split():
        if tok in ("+", "-", "*", "//", "%"):
            if len(stack) < 2:
                raise ValueError(f"stack underflow at {tok}")
            b = stack.pop()
            a = stack.pop()
            if tok == "+":
                stack.append(a + b)
            elif tok == "-":
                stack.append(a - b)
            elif tok == "*":
                stack.append(a * b)
            elif tok == "//":
                stack.append(a // b)
            else:
                stack.append(a % b)
        else:
            stack.append(int(tok))
    if len(stack) != 1:
        raise ValueError(f"bad stack size: {len(stack)}")
    return stack[0]


def main() -> None:
    tests = [
        "3 4 + 2 * 7 //",
        "15 7 1 1 + - // 3 * 2 1 1 + + -",
        "-7 3 //",
        "-7 3 %",
        "5 +",
        "10 0 //",
        "1 2 3",
        "99 abc +",
    ]
    ok = 0
    for t in tests:
        try:
            print("ok", eval_rpn(t))
            ok += 1
        except ValueError as err:
            print("val", err)
        except ZeroDivisionError:
            print("div0")
    print("passed", ok)


main()
