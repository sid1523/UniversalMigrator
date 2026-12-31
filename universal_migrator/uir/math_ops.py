"""Signatures of math operations directly supported by the IR.

The shared subset uses identical spellings in Python and Java. Library
discovery handles unfamiliar calls separately after argument inference.
"""
from types import MappingProxyType

SHARED_MATH = MappingProxyType({
    "sqrt": 1, "pow": 2, "exp": 1, "log": 1, "log10": 1,
    "sin": 1, "cos": 1, "tan": 1, "asin": 1, "acos": 1, "atan": 1,
    "atan2": 2, "sinh": 1, "cosh": 1, "tanh": 1, "floor": 1, "ceil": 1,
})
PYTHON_MATH = MappingProxyType({
    **SHARED_MATH, "log2": 1, "fabs": 1, "fmod": 2, "isnan": 1,
    "isinf": 1, "gcd": 2, "lcm": 2, "isqrt": 1,
})
