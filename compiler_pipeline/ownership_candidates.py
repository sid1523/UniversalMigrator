"""Correlate observed ownership paths with the static CFG and type-check Rust candidates."""
from pathlib import Path
from tempfile import TemporaryDirectory

from universal_migrator.io import source_path
from compiler_pipeline.native.semantic_core import _run, _tool


KINDS = ('shared_borrow','mutable_borrow','box','vector','raw_pointer')


def check(root, static, traces, candidates, *, trusted=False):
    if not trusted:
        raise ValueError('trusted Rust candidate sources required')
    if not isinstance(traces,list) or not 1 <= len(traces) <= 64 or not isinstance(candidates,dict) or not candidates:
        raise ValueError('explicit ownership traces and Rust candidates required')
    if candidates.keys() - set(KINDS):
        raise ValueError('unknown ownership candidate kind')
    blocks = {block['name']:block for block in static['cfg']}
    covered = set()
    for trace in traces:
        if (not isinstance(trace,list) or not 1 <= len(trace) <= 10000 or any(
                not isinstance(label,str) or label not in blocks for label in trace)
                or trace[0]!=static['entry'] or blocks[trace[-1]]['successors']):
            raise ValueError('trace must describe one complete path in the ownership CFG')
        if any(right not in blocks[left]['successors'] for left,right in zip(trace,trace[1:])):
            raise ValueError('trace traverses an unmodeled ownership transition')
        covered.update(trace)
    result = {'status':'MANUAL_REVIEW_REQUIRED','trace_count':len(traces),'covered_blocks':sorted(covered),
              'unobserved_blocks':sorted(blocks.keys()-covered),'attempts':[],'candidate':None,
              'emission_authorized':False}
    if static['status']!='NO_ISSUE_IN_MODELED_EVENTS':
        return result
    tool = _tool('rustc')
    seen = set()
    with TemporaryDirectory() as temporary:
        for kind in KINDS:
            if kind not in candidates:
                continue
            source = source_path(Path(root).resolve(),candidates[kind],{'.rs'},seen)
            snapshot = source.read_bytes()
            if len(snapshot)>1024*1024:
                raise ValueError('ownership candidate byte budget exceeded')
            command = [tool,'--crate-name','ownership_candidate','--crate-type=lib','--edition=2021',
                       '--emit=metadata','-o',str(Path(temporary)/'candidate.rmeta')]
            if kind != 'raw_pointer':
                command.append('-Funsafe_code')
            run = _run([*command,str(source)],cwd=source.parent,timeout=30)
            accepted = run['returncode']==0 and not run['timeout']
            if source.read_bytes()!=snapshot:
                raise ValueError('Rust ownership candidate changed during compiler validation')
            result['attempts'].append({'kind':kind,'status':'TYPE_CHECKED' if accepted else 'REJECTED',
                                       'diagnostic':run['stderr'].decode(errors='replace')[:4000]})
            if accepted:
                result.update(status='RUST_CANDIDATE_TYPE_CHECKED',candidate=kind)
                break
    return result
