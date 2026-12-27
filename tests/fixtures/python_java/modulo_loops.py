def g(xs: list[int]) -> int:
    t=0
    for x in xs: t+=x%5
    return t
def main():
    print(g([-1,-6,7]))
    m=[[-3,4],[5,-9]]
    print(m[0][0]%2,m[1][1]%4)
main()
