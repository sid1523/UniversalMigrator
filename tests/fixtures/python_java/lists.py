def main():
    a=[5,3,8]
    b=a
    b.append(1)
    c=list(a)
    c[0]=0
    print(len(a),a[0],a[-1],c[0],sum(a),sorted(a)[0])
    a.sort()
    print(a[0],b[0],a.index(5),3 in a)
main()
