"""Tuple IR constructors for portable object lowering."""
from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.legacy.exception_contract import TAGS as EXCEPTION_TAGS


EXCEPTION_NAMES = set(EXCEPTION_TAGS)


L=lambda v: ('literal','bool' if type(v) is bool else 'int',v)


V=lambda n: ('var',n)


B=lambda op,a,b: ('binary',op,a,b)


def require(ok,msg):
    if not ok: raise Unsupported(msg)
