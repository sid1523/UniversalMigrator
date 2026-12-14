"""Portable object translation and compatibility imports."""
from universal_migrator.ir.object_nodes import (
    require as require,
    EXCEPTION_NAMES as EXCEPTION_NAMES,
    L as L,
    V as V,
    B as B,
)
from universal_migrator.frontends.advanced_python import AdvancedParser as AdvancedParser
from universal_migrator.ir.object_typing import AdvancedIR as AdvancedIR, pure_functions as pure_functions
from universal_migrator.ir.object_normalization import Normalize as Normalize
from universal_migrator.emit.managed_runtime import (
    C_MANAGED_HEAD as C_MANAGED_HEAD,
    C_MANAGED_RELEASE as C_MANAGED_RELEASE,
    C_MANAGED_SWEEP as C_MANAGED_SWEEP,
    C_MANAGED_COLLECT as C_MANAGED_COLLECT,
    C_MANAGED_TAIL as C_MANAGED_TAIL,
    JAVA_MANAGED as JAVA_MANAGED,
    CSHARP_MANAGED as CSHARP_MANAGED,
    C_PARALLEL as C_PARALLEL,
    PARALLEL as PARALLEL,
)
from universal_migrator.emit.advanced import (
    AdvancedEmit as AdvancedEmit,
    translate_advanced as translate_advanced,
)
