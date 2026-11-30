unsigned f(unsigned *p, unsigned *q, unsigned n) { unsigned x=0; for(unsigned i=0;i<n;i++) { *p=i; x+=*q; } return x; }
