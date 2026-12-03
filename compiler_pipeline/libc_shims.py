"""C-runtime forwarding shims for compiler-resolved catalog calls."""
from dataclasses import dataclass


@dataclass(frozen=True)
class ABIType:
    c: str
    rust: str


VOID=ABIType('void','()')
INT=ABIType('int','c_int')
LONG=ABIType('long','c_long')
SIZE=ABIType('size_t','usize')
MUT=ABIType('void *','*mut c_void')
CONST=ABIType('const void *','*const c_void')
STR=ABIType('const char *','*const c_char')
BUF=ABIType('char *','*mut c_char')
FILE=ABIType('FILE *','*mut CFile')

SIGNATURES = {
    'memcmp':(INT,(CONST,CONST,SIZE)), 'memcpy':(MUT,(MUT,CONST,SIZE)),
    'memmove':(MUT,(MUT,CONST,SIZE)), 'memset':(MUT,(MUT,INT,SIZE)),
    'memchr':(MUT,(CONST,INT,SIZE)), 'strlen':(SIZE,(STR,)),
    'strcmp':(INT,(STR,STR)), 'strncmp':(INT,(STR,STR,SIZE)),
    'strcpy':(BUF,(BUF,STR)), 'strchr':(BUF,(STR,INT)),
    'malloc':(MUT,(SIZE,)), 'calloc':(MUT,(SIZE,SIZE)),
    'free':(VOID,(MUT,)), 'realloc':(MUT,(MUT,SIZE)),
    'fclose':(INT,(FILE,)), 'feof':(INT,(FILE,)), 'ferror':(INT,(FILE,)),
    'fflush':(INT,(FILE,)), 'fgetc':(INT,(FILE,)), 'fopen':(FILE,(STR,STR)),
    'fputc':(INT,(INT,FILE)), 'fputs':(INT,(STR,FILE)), 'puts':(INT,(STR,)), 'fread':(SIZE,(MUT,SIZE,SIZE,FILE)),
    'remove':(INT,(STR,)), 'rename':(INT,(STR,STR)), 'fseek':(INT,(FILE,LONG,INT)),
    'ftell':(LONG,(FILE,)), 'fwrite':(SIZE,(CONST,SIZE,SIZE,FILE)),
}


def render(symbols, prefix):
    declarations = []
    imports = []
    wrappers = []
    uses = set()
    for symbol in sorted(symbols):
        ret,args = SIGNATURES[symbol]
        bridge = prefix + symbol
        signature = ', '.join(arg.c for arg in args)
        declarations.append(f'_Static_assert(__builtin_types_compatible_p(__typeof__({symbol}), '
                            f'{ret.c} ({signature})), "C runtime signature changed: {symbol}");')
        declarations.append(f'extern {ret.c} {bridge}({signature});')
        rust_signature = ', '.join(f'a{i}: {arg.rust}' for i,arg in enumerate(args))
        values = ', '.join(f'a{i}' for i in range(len(args)))
        imports.extend((f'    #[link_name = "{symbol}"]',f'    fn c_{symbol}({rust_signature}) -> {ret.rust};'))
        wrappers.extend(('#[no_mangle]',f'pub unsafe extern "C" fn {bridge}({rust_signature}) -> {ret.rust} {{',
                         f'    unsafe {{ c_{symbol}({values}) }}','}',''))
        uses.update(typ.rust.rsplit(' ',1)[-1] for typ in (ret,*args))
    ffi = sorted(type_name for type_name in uses if type_name.startswith('c_'))
    prelude = ['use core::ffi::{'+', '.join(ffi)+'};'] if ffi else []
    if 'CFile' in uses:
        prelude.extend(('#[repr(C)]','pub struct CFile { opaque: [u8; 0] }'))
    return '\n'.join(declarations)+'\n', '\n'.join((*prelude,'extern "C" {',*imports,'}',*wrappers))+'\n'
