"""Single registration and lookup point for typed framework fragments."""
from collections import defaultdict

from framework_extended import EXTRA as EXTRA5, EMITTERS as EMITTERS5
from framework_round6 import EXTRA6, EMITTERS6

from framework_round7 import EXTRA7, EMITTERS7
from framework_round8 import EXTRA8, EMITTERS8


def merge_extensions(*groups):
    specs, handlers = {}, {}
    for operations, emitters in groups:
        if operations.keys() != emitters.keys() or operations.keys() & specs.keys():
            raise RuntimeError("duplicate or incomplete framework operation registry")
        if not all(callable(handler) for handler in emitters.values()):
            raise RuntimeError("invalid framework operation handler")
        specs.update(operations)
        handlers.update(emitters)
    return specs, handlers


def operation_index(operations, types, libraries):
    if operations.keys() != types.keys():
        raise RuntimeError("missing framework type contract")
    index = defaultdict(list)
    for operation, apis in operations.items():
        if not types[operation] or not apis or apis.keys() - libraries.keys():
            raise RuntimeError(f"invalid API or type contract for {operation}")
        for library in apis:
            for value_type in types[operation]:
                index[library, value_type].append(operation)
    return {key: tuple(names) for key, names in index.items()}


EXTRA, EMITTERS = merge_extensions(
    (EXTRA5, EMITTERS5), (EXTRA6, EMITTERS6), (EXTRA7, EMITTERS7), (EXTRA8, EMITTERS8)
)
