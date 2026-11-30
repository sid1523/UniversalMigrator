# Migration invariants and counterexamples

The arguments below apply to the stated models. The tests independently exercise finite input families. The checkout has no Git metadata, so historical coverage is based on the supplied v0.14 audit, release notes, and regression tests.

## MIR call reachability

**Claim.** For each MIR function, `transitive_calls` lists exactly the functions reachable by one or more calls, ordered by name. A function appears in its own list precisely when it participates in a call cycle.

Let `E` be the directed call graph, with an edge for every validated call, including calls nested in arguments. Every edge ends at a declaration in the submitted program because the collection step rejects missing or mismatched declarations. Distinct callee names receive distinct bits, so bitwise OR implements set union. Decoding scans bits in increasing order, which gives sorted names.

For an acyclic graph the topological traversal processes each callee before its callers. For a function `f`, every positive-length path begins with some edge from `f` to `g`. The rest is either empty or a positive-length path from `g`. Thus the required row for `f` is the union of `{g} ∪ R(g)` over its callees. The empty union is correct for leaves. Induction over traversal order proves the claim.

For cyclic graphs let `R(k, f, g)` mean that a positive-length path from `f` to `g` exists with internal vertices among the first `k` pivots. Direct edges give `R(0, f, g)`. Adding pivot `p` gives

`R(k+1, f, g) = R(k, f, g) or (R(k, f, p) and R(k, p, g))`.

If a witnessing walk visits `p` more than once internally, omit the segment between its first and last internal visits. Splitting at the remaining internal visit gives the two subpaths. Conversely, concatenating the subpaths yields a witness. The row and column for `p` cannot change at this pivot because the recurrence reduces to the old value when either endpoint is `p`. Consequently the in-place update implements the same recurrence. Vertices with no incoming edge cannot occur internally, and vertices with no outgoing edge cannot be pivots on a path. Once all relevant pivots have been visited, the induction proves the claim for every finite closed call graph. The test compares both traversals against an independent search over all 512 directed graphs on three labeled vertices, including loops.

## Strict Java arithmetic emission

**Claim.** For accepted scalar Java statements, replacing each nested emitted operation with a fresh Python temporary preserves the expression value and bounds the Python expression depth independently of source expression length.

For a signed width `w`, let `H = 2 ** (w - 1)`. Python computes `((v + H) % (2 * H)) - H`, the unique signed representative of `v` in the interval `[-H, H - 1]`. The add, subtract and multiply emitters apply this function to the exact integer result. For a nonzero divisor, the division helper applies the quotient's sign to `abs(a) // abs(b)`. The remainder helper computes `a - q * b` using that unwrapped quotient. For the signed minimum divided by `-1`, wrapping the quotient gives the signed minimum and the remainder evaluates to zero. A zero divisor is rejected during translation. Operands use the greater source width, and narrowing a compound assignment applies the same representative map again at the destination width.

Induct on expression construction. A literal denotes its exact value and a local denotes the value last assigned to it. Each operation emits an assignment using only its already available operands. The fresh temporary is separate from all translated locals and exists before its first use. The arithmetic argument gives the inductive step. Printing reads the resulting value and assignment updates the local after its input expression has been evaluated. Parentheses in Java affect construction order, while each emitted Python RHS contains only a fixed template with atom operands.

**Counterexample in the earlier emitter.** `System.out.println(...);` with 110 copies of `1` joined by `+` is accepted but previously produced a Python `SyntaxError: too many nested parentheses`. The generated property exercises long accepted chains and the arithmetic model checks both supported widths, promotion, and signed boundary operands.

## SSA structure and derivation

**Counterexample.** In HIR for `unsigned f(void) { unsigned x=0; x=1; return x; }`, both SSA definitions of `x` dominate the return and have the expected type. Relinking the return to the first definition passes structural validation and changes the result from 1 to 0. Exact derivation replay rejects that graph. The property checks every earlier definition in straight-line sequences of two through eight assignments. Replay assumes the caller authenticates the input HIR.

## Bounded analyses

For the repeated-addition family in A06, the expanded tree starts with one parameter occurrence. Each doubling adds one root and two copies of the previous tree. By induction the occurrence count after `d` doublings is `2 ** (d + 1) - 1`. The 2,048-occurrence bound permits the depth-10 member of this IR family and rejects every member at depth 11 or greater, including when both operands reference the same object.

For a well-formed ownership CFG and fixed event sequences, canonical sorting makes the next work item independent of successor ordering and Python hash iteration. The initial queue and state are fixed. Given identical queues at a step, the analysis takes the same item, evaluates the same events, canonically sorts each deduplicated state set, and appends successors in sorted order. Induction gives identical visited states and identical budget decisions, and sorting the diagnostic tuples makes their output order deterministic.

The corpus scan wraps its input iterator with a prefix of length `max_files`. Each yielded entry consumes one slot, including paths that are later skipped. The iterator is advanced at most that many times. An error while advancing within the prefix is recorded after the rows already accepted. An error beyond the prefix cannot affect the report because that position is never requested.

## Additional invariants checked

| Evidence | Input family |
| --- | --- |
| A01, A02 | Java keywords in class, parameter and local positions. Ownership reports across successor orderings, path budgets and eight hash seeds. |
| A03–A05 | Character literals, preprocessor contexts and unchanged C callers linked to C++ definitions. These checks require Clang and the supported Linux libc. |
| A06 | Shared subtrees with exponentially many expanded occurrences respect the scalar IR budget. |
| A07–A10 | Macro occurrence counts, nested callable attribution, qualified member definitions and namespace/global initializers. These checks require Clang and POSIX. |
| A11–A16 | Nested Rust generic arguments, original-byte Python digests across encodings, C# arrow spacing, normalized archive identities, bounded iterator consumption, and prefix preservation on walk errors. |
| A17 | Callee-first closed selection and atomic recursive groups over 512 graphs, with and without an unsupported callee. The selection property uses an inventory and lowering model. Native integration requires Clang and POSIX. |
| Earlier regressions | Optimizer value and trap preservation, nested duplicate manifest keys, affine singleton intervals, witness construction and exact certificate claim types. |

## Reproduction

```powershell
python -m unittest discover -v
python test_properties.py
python -m benchmarks.mir_reachability --size 1800 --repeats 1 --compare-closure
```

The benchmark compares complete MIR summary objects against the preceding closure algorithm. It constructs the HIR directly, so it measures the MIR summary phase without parsing, tool startup, code generation, or target execution. One local run on Python 3.13 measured 0.441 seconds against 76.794 seconds (174×) and produced identical summaries.

Test discovery found 216 tests with the Java 17 JDK on PATH. Of those, 155 passed and 61 were skipped because optional toolchains or libraries were unavailable. Production Python shrank from 20,199 to 20,130 physical lines across 69 files, excluding tests, benchmarks, examples and validation material.
