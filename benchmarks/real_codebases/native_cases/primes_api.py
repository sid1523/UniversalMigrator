"""Exercise every public function in the pinned package on its typed domain."""
from primes import add, is_prime, primes_up_to

for n in range(-5, 251):
    print(add(n, 3))
    print(is_prime(n))
    values = primes_up_to(n)
    print(len(values))
    for j in range(len(values)):
        print(values[j])
