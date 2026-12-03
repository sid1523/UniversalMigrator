"""Stable explicit-exception type tags used by the portable managed backend."""
# Runtime-generated exceptions (bounds, arithmetic, I/O) are not caught by this
# contract. Only the explicit raise operations accepted by AdvancedParser are.
NAMES = ('ValueError','TypeError','IndexError','KeyError','OverflowError','ZeroDivisionError',
         'LookupError','ArithmeticError')
TAGS = {name: i+1 for i,name in enumerate(NAMES)}
CATCHES = {name: (tag,) for name,tag in TAGS.items()}
CATCHES['LookupError'] += (TAGS['IndexError'],TAGS['KeyError'])
CATCHES['ArithmeticError'] += (TAGS['OverflowError'],TAGS['ZeroDivisionError'])
