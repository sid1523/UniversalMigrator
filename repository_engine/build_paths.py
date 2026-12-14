"""Paths and XML shared by static build readers."""
import posixpath
import re
import xml.etree.ElementTree as ET

_DTD_ENTITY_RE = re.compile(r'<!\s*(?:DOCTYPE|ENTITY)', re.I)


def rel(base, value):
    if not isinstance(value,str) or not value or '\\' in value or ':' in value or value.startswith('/') or '\x00' in value:
        raise ValueError('nonportable path: '+repr(value))
    p = posixpath.normpath(posixpath.join(base,value))
    if p == '..' or p.startswith('../'): raise ValueError('path escapes repository: '+value)
    return p


def xml(data, *, max_depth=256):
    # Reject DTD/entity declarations, including non-UTF8 tricks, and deep nesting DoS.
    text = data.decode('utf-8-sig') if isinstance(data, (bytes, bytearray)) else data
    if '\x00' in text or _DTD_ENTITY_RE.search(text):
        raise ValueError('DTD/entity unsupported')
    root = ET.fromstring(text)
    stack = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        if depth > max_depth:
            raise ValueError(f'XML nesting exceeds {max_depth}')
        node.tag = node.tag.rsplit('}', 1)[-1]
        stack.extend((child, depth + 1) for child in node)
    return root

