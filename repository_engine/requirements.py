"""Expand local requirements includes from the already hashed inventory."""
import hashlib
import re
from collections import deque
from pathlib import PurePosixPath as P

from .builds import rel
from .inventory import read_regular

_REQ_COMMENT_RE = re.compile(r'\s+#')


def expand(root,graph,manifests,limits):
    queue=deque(sorted(f for f in manifests if graph.nodes[f]['build_system']=='requirements')); seen=set(); extra_bytes=0
    while queue:
        fid=queue.popleft()
        if fid in seen: continue
        seen.add(fid); base=str(P(graph.nodes[fid]['path']).parent)
        try: text=manifests[fid].decode('utf-8-sig')
        except UnicodeError: continue
        for line in text.splitlines():
            line=_REQ_COMMENT_RE.split(line.strip(),maxsplit=1)[0]
            if not line.startswith(('-r ','--requirement ')): continue
            value=line.split(None,1)[1]
            try: path=rel(base,value)
            except ValueError: continue
            dst='file:'+path; node=graph.nodes.get(dst,{})
            if not node.get('sha256') or node.get('language') or node.get('build_system') not in (None,'requirements'): continue
            if dst not in manifests:
                try:
                    if extra_bytes+node['size']>limits.total_bytes: raise ValueError('include byte limit')
                    data=read_regular(root/path,min(limits.file_bytes,max(1,node['size'])))
                    if hashlib.sha256(data).hexdigest()!=node['sha256']: raise ValueError('include changed')
                except (ValueError,OSError): graph.diag(fid,'REQUIREMENTS_INCLUDE_REJECTED',path); continue
                extra_bytes+=len(data); manifests[dst]=data
                node['build_system']='requirements'; node['role']='build'
            queue.append(dst)
