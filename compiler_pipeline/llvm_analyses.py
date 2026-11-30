"""Run LLVM's actual analysis printers via its stable C pass-manager API.
Native code runs in a separate bounded subprocess; printer output is evidence,
not a stable machine-readable interface or migration authorization.
"""
import ctypes as C
import ctypes.util
from pathlib import Path
import subprocess
import sys

PASSES = 'function(sroa,instcombine,simplifycfg,aa-eval,print<memoryssa>,print<scalar-evolution>)'


def worker(library, path, passes):
    lib = C.CDLL(library)
    ptr = C.c_void_p

    def bind(name, result, *args):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
        return fn

    ctx = bind('LLVMContextCreate', ptr)()
    options = None
    module = ptr()
    try:
        buf = ptr()
        msg = ptr()
        dispose_message = bind('LLVMDisposeMessage', None, ptr)
        if bind('LLVMCreateMemoryBufferWithContentsOfFile', C.c_int, C.c_char_p,
                C.POINTER(ptr), C.POINTER(ptr))(str(path).encode(), C.byref(buf), C.byref(msg)):
            try:
                raise ValueError(C.string_at(msg).decode(errors='replace'))
            finally:
                dispose_message(msg)
        # LLVMParseIRInContext consumes the buffer, including on failure.
        if bind('LLVMParseIRInContext', C.c_int, ptr, ptr, C.POINTER(ptr), C.POINTER(ptr))(
                ctx, buf, C.byref(module), C.byref(msg)):
            try:
                raise ValueError(C.string_at(msg).decode(errors='replace'))
            finally:
                dispose_message(msg)
        if bind('LLVMVerifyModule', C.c_int, ptr, C.c_int, C.POINTER(ptr))(module, 2, C.byref(msg)):
            try:
                raise ValueError(C.string_at(msg).decode(errors='replace'))
            finally:
                dispose_message(msg)
        if msg:
            dispose_message(msg)
        options = bind('LLVMCreatePassBuilderOptions', ptr)()
        bind('LLVMPassBuilderOptionsSetVerifyEach', None, ptr, C.c_int)(options, 1)
        err = bind('LLVMRunPasses', ptr, ptr, C.c_char_p, ptr, ptr)(module, passes.encode(), None, options)
        if err:
            message = bind('LLVMGetErrorMessage', ptr, ptr)(err)
            try:
                raise ValueError(C.string_at(message).decode(errors='replace'))
            finally:
                bind('LLVMDisposeErrorMessage', None, ptr)(message)
    finally:
        if options:
            bind('LLVMDisposePassBuilderOptions', None, ptr)(options)
        if module:
            bind('LLVMDisposeModule', None, ptr)(module)
        bind('LLVMContextDispose', None, ptr)(ctx)


def inspect(path, *, trusted=False, timeout=30):
    if not trusted:
        raise ValueError('trusted LLVM IR required')
    library = next((lib for v in (22, 21, 20, 19, 18, 17, 16)
                    if (lib := ctypes.util.find_library(f'LLVM-{v}'))), None)
    if not library:
        return {'status': 'UNAVAILABLE', 'reason': 'LLVM shared library not found'}
    try:
        proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), library,
                               str(Path(path).resolve()), PASSES], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {'status': 'REJECTED', 'reason': 'LLVM analysis timed out'}
    output = proc.stderr.decode(errors='replace') + proc.stdout.decode(errors='replace')
    return {'status': 'LLVM_ANALYSES' if proc.returncode == 0 else 'REJECTED',
            'library': library, 'pipeline': PASSES, 'printer_output': output,
            'emission_authorized': False}


if __name__ == '__main__':
    worker(*sys.argv[1:])
