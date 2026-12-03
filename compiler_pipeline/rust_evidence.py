"""Read compiler MIR and optional concrete syntax for a trusted Rust crate root."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import subprocess


def inspect(path, *, trusted=False, timeout=30, edition='2021'):
    if not trusted or edition not in ('2018','2021','2024'):
        raise ValueError('trusted Rust source with a supported edition required')
    rustc = shutil.which('rustc')
    if not rustc:
        return {'status':'UNAVAILABLE','reason':'rustc required'}
    path = Path(path).resolve()
    data = path.read_bytes()
    if len(data) > 2*1024*1024:
        raise ValueError('Rust source byte budget exceeded')
    with TemporaryDirectory() as tmp:
        output = Path(tmp)/'crate.mir'
        run = subprocess.run([rustc,'--crate-name','migration_source','--crate-type=lib',f'--edition={edition}',
                              '--emit=mir',str(path),'-o',str(output)],cwd=path.parent,
                             timeout=timeout,capture_output=True)
        if run.returncode:
            return {'status':'REJECTED','diagnostics':run.stderr.decode(errors='replace')[:8000]}
        if output.stat().st_size > 16*1024*1024:
            raise ValueError('Rust compiler MIR byte budget exceeded')
        mir = output.read_text(encoding='utf-8')
    if path.read_bytes() != data:
        raise ValueError('source changed')
    return {'status':'RUSTC_MIR','source_sha256':sha256(data).hexdigest(),'mir':mir,
            'syntax_tree':_syntax(data),'edition':edition,'migration_authorized':False}


def _syntax(data):
    try:
        from tree_sitter import Language, Parser
        import tree_sitter_rust
    except ImportError:
        return None
    root = Parser(Language(tree_sitter_rust.language())).parse(data).root_node
    count = 0

    def convert(node, depth):
        nonlocal count
        count += 1
        if count > 100000 or depth > 160:
            raise ValueError('Rust syntax tree budget exceeded')
        return {'kind':node.type,'start_byte':node.start_byte,'end_byte':node.end_byte,
                'has_error':node.has_error,'children':[convert(child,depth+1) for child in node.named_children]}

    return convert(root,0)
