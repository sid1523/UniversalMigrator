"""Safe Rust emission for compiler-extracted local C int allocation graphs."""

from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.native.semantic_core import _run, _tool


def _classify_single_owner(events):
    """Identify allocation sites and pointers that never alias (eligible for direct Box)."""
    copied = set()
    var_sites = {}
    site_vars = {}
    for event in events:
        op = event['op']
        if op == 'copy':
            if event.get('dest'):
                copied.add(event['dest'])
            if event.get('src'):
                copied.add(event['src'])
        elif op == 'alloc':
            var_sites.setdefault(event['dest'], set()).add(event['site'])
            site_vars.setdefault(event['site'], set()).add(event['dest'])
    direct_vars = set()
    direct_sites = set()
    for var, allocated_sites in var_sites.items():
        if var in copied or len(allocated_sites) != 1:
            continue
        site, = allocated_sites
        if site_vars.get(site) == {var}:
            direct_vars.add(var)
            direct_sites.add(site)
    return direct_vars, direct_sites


def verify_rust_lowering_memory(report, literal_stores):
    """Verify via umig-lir-v1 and memory-model equivalence that Rust lowering preserves ownership/aliasing."""
    from compiler_pipeline import lir, memory_model

    src_lir = lir.from_ownership_report(report, language='c', literal_stores=literal_stores)
    tgt_lir = lir.lower_lir_for_target(src_lir, lir.contract_for_language('rust'))
    eq = memory_model.verify_memory_equivalence(src_lir, tgt_lir)
    if eq['status'] != 'EQUIVALENT':
        raise ValueError(f'Rust ownership lowering failed memory-model equivalence: {eq["status"]}')
    return eq


def emit(report, literal_stores):
    if report['status'] != 'NO_ISSUE_IN_MODELED_EVENTS':
        raise ValueError('Rust ownership emission requires a complete issue-free analysis')
    blocks = {block['name']: block for block in report['cfg']}
    supported = {'alloc', 'copy', 'free', 'null', 'read', 'write', 'assume_nonnull', 'assume_null'}
    events = [event for block in blocks.values() for event in block['events']]
    if any(event['op'] not in supported for event in events):
        raise ValueError('Rust ownership emission requires local allocations, aliases, reads, and literal writes')
    names = sorted({event[field] for event in events for field in ('dest', 'src') if event[field]})
    pointers = {name: f'pointer{i}' for i, name in enumerate(names)}
    direct_vars, direct_sites = _classify_single_owner(events)
    all_sites = sorted({event['site'] for event in events if event['op'] == 'alloc'})
    indexed_sites = {site: i for i, site in enumerate(s for s in all_sites if s not in direct_sites)}
    labels = {name: i for i, name in enumerate(blocks)}
    lines = ['#![forbid(unsafe_code)]', '', f'pub fn r#{report["function"]}() {{']
    if indexed_sites:
        lines.append(
            f'    let mut allocations: [Option<Vec<std::ffi::c_int>>; {len(indexed_sites)}] = std::array::from_fn(|_| None);'
        )
    for orig_name, pointer in pointers.items():
        if orig_name in direct_vars:
            lines.append(f'    let mut {pointer}: Option<Box<[std::ffi::c_int]>> = None;')
        else:
            lines.append(f'    let mut {pointer}: Option<usize> = None;')
    lines.extend([f'    let mut block = {labels[report["entry"]]}usize;', '    loop {', '        match block {'])
    for label, block in blocks.items():
        lines.append(f'            {labels[label]} => {{')
        write_count = sum(1 for event in block['events'] if event['op'] == 'write')
        for event_index, event in enumerate(block['events']):
            op = event['op']
            if op == 'alloc':
                dest = event['dest']
                if dest in direct_vars:
                    lines.extend([
                        '                let mut allocation = Vec::<std::ffi::c_int>::new();',
                        '                let allocated = allocation.try_reserve_exact(1).is_ok();',
                        '                if allocated { allocation.push(0); }',
                        f'                {pointers[dest]} = allocated.then(|| allocation.into_boxed_slice());',
                    ])
                else:
                    site = indexed_sites[event['site']]
                    lines.extend(['                let mut allocation = Vec::new();',
                                  '                let allocated = allocation.try_reserve_exact(1).is_ok();',
                                  '                if allocated { allocation.push(0); }',
                                  f'                allocations[{site}] = allocated.then_some(allocation);',
                                  f'                {pointers[dest]} = allocated.then_some({site});'])
            elif op == 'read':
                src = event['src']
                pointer = pointers[src]
                if src in direct_vars:
                    lines.append(f'                let _ = {pointer}.as_deref().expect("validated non-null pointer")[0];')
                else:
                    lines.extend([f'                let site = {pointer}.expect("validated non-null pointer");',
                                  '                let _ = allocations[site].as_ref().expect("validated live allocation")[0];'])
            elif op == 'write':
                src = event['src']
                pointer = pointers[src]
                key = (label, event_index)
                if key in literal_stores:
                    stored = literal_stores[key]
                elif write_count == 1 and label in literal_stores:
                    stored = literal_stores[label]
                else:
                    raise ValueError(f'missing literal store for block {label} event {event_index}')
                if src in direct_vars:
                    lines.append(f'                {pointer}.as_deref_mut().expect("validated non-null pointer")[0] = {stored};')
                else:
                    lines.extend([f'                let site = {pointer}.expect("validated non-null pointer");',
                                  f'                allocations[site].as_mut().expect("validated live allocation")[0] = {stored};'])
            elif op == 'free':
                src = event['src']
                pointer = pointers[src]
                if src in direct_vars:
                    lines.append(f'                std::mem::drop({pointer}.take());')
                else:
                    lines.append(f'                if let Some(site) = {pointer} {{ std::mem::drop(allocations[site].take()); }}')
            elif op == 'null':
                lines.append(f'                {pointers[event["dest"]]} = None;')
            elif op == 'copy':
                lines.append(f'                {pointers[event["dest"]]} = {pointers[event["src"]]};')
        successors = block['successors']
        if not successors:
            lines.append('                break;')
        elif len(successors) == 1:
            lines.append(f'                block = {labels[successors[0]]};')
        elif len(successors) == 2:
            constraints = {}
            branch_pointers = set()
            for next_block in successors:
                next_events = blocks[next_block]['events']
                if not next_events or next_events[0]['op'] not in ('assume_nonnull', 'assume_null'):
                    raise ValueError(f'ownership branch successor {next_block} missing null assumption')
                constraints[next_events[0]['op']] = next_block
                branch_pointers.add(next_events[0]['src'])
            if set(constraints) != {'assume_nonnull', 'assume_null'} or len(branch_pointers) != 1:
                raise ValueError(f'ownership branch at block {label} requires complementary null assumptions on one pointer')
            nonnull, null = constraints['assume_nonnull'], constraints['assume_null']
            pointer = pointers[blocks[nonnull]['events'][0]['src']]
            lines.append(f'                block = if {pointer}.is_some() {{ {labels[nonnull]} }} else {{ {labels[null]} }};')
        else:
            raise ValueError(f'unsupported branch arity {len(successors)} at block {label}')
        lines.append('            }')
    lines.extend(['            _ => unreachable!(),', '        }', '    }', '}'])
    code = '\n'.join(lines) + '\n'
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        source = root / 'ownership.rs'
        source.write_text(code, encoding='utf-8')
        command = [_tool('rustc'), '--edition=2021', '--crate-type=lib', '--emit=metadata', source.name]
        result = _run(command, cwd=root, timeout=30)
        if result['returncode'] != 0 or result['timeout']:
            raise ValueError('Rust ownership emission rejected by rustc: ' + result['stderr'].decode(errors='replace')[:4000])
    return code
