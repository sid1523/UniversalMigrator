"""Explicit semantic lowering for isolated floating-point and atomic operations.
These are typed extension APIs, not arbitrary-source extraction or proof systems.
"""
from __future__ import annotations

from dataclasses import dataclass

import compiler_pipeline.native.semantic_core as s


@dataclass(frozen=True)
class FloatContract:
    width: int
    operation: str
    rounding: str = 'nearest_ties_even'
    finite_operands_and_result: bool = False
    gradual_underflow: bool = False
    no_observable_fp_environment: bool = False
    no_fast_math: bool = False

def lower_float(name,contract,target):
    s.ident(name); c=contract; lang=target.language
    if type(c.width) is not int or c.width not in (32,64) or c.operation not in ('add','sub','mul','div') or c.rounding!='nearest_ties_even' or not all(x is True for x in (c.finite_operands_and_result,c.gradual_underflow,c.no_observable_fp_environment,c.no_fast_math)):
        raise s.SemanticError('FLOAT_CONTRACT_UNPROVEN','IEEE binary32/64, finite domain, default rounding, gradual underflow and no observable FP environment required')
    t='f'+str(c.width) if lang=='rust' else 'float' if c.width==32 else 'double';op=s.OPS[c.operation]
    if lang=='rust': code=f'pub fn {name}(a: {t}, b: {t}) -> {t} {{ a {op} b }}\n'
    else:
        check='static_assert' if lang=='cpp' else '_Static_assert'
        code='#include <float.h>\n'+f'{check}(FLT_RADIX == 2 && FLT_MANT_DIG == 24 && FLT_MAX_EXP == 128 && DBL_MANT_DIG == 53 && DBL_MAX_EXP == 1024 && FLT_EVAL_METHOD == 0, "unsupported floating-point model");\n'+f'{t} {name}({t} a, {t} b) {{ return a {op} b; }}\n'
    return {'code':code,'status':'CONDITIONAL_FLOAT_LOWERING','proof':False,'requirements':['Caller establishes finite operands/result and nonzero divisor for division','IEEE binary32/binary64 with round-to-nearest ties-to-even and gradual underflow on both targets','No trapping math, fast-math, altered rounding, FTZ/DAZ or observation of exception flags','NaN payloads, infinity, libm, fused operations and arbitrary FP environments unsupported']}

_ORDERS={'relaxed':('memory_order_relaxed','Relaxed'),'acquire':('memory_order_acquire','Acquire'),'release':('memory_order_release','Release'),'acq_rel':('memory_order_acq_rel','AcqRel'),'seq_cst':('memory_order_seq_cst','SeqCst')}
@dataclass(frozen=True)
class AtomicContract:
    width: int
    operation: str
    ordering: str
    lifetime_and_aliasing_confirmed: bool = False
    platform_atomic_support_confirmed: bool = False

def lower_atomic(name,c,target):
    s.ident(name); lang=target.language
    if type(c.width) is not int or c.width not in (8,16,32,64) or c.operation not in ('load','store','exchange','fetch_add','fetch_sub','fetch_and','fetch_or','fetch_xor') or c.ordering not in _ORDERS:
        raise s.SemanticError('ATOMIC_CONTRACT_UNSUPPORTED',repr(c))
    if not (c.lifetime_and_aliasing_confirmed is True and c.platform_atomic_support_confirmed is True): raise s.SemanticError('ATOMIC_CONTRACT_UNPROVEN','object validity, aliasing and platform support required')
    if (c.operation=='load' and c.ordering in ('release','acq_rel')) or (c.operation=='store' and c.ordering in ('acquire','acq_rel')): raise s.SemanticError('ATOMIC_ORDER_INVALID',c.ordering)
    t='u'+str(c.width); native='uint'+str(c.width)+'_t'; ct,rt=_ORDERS[c.ordering]; ret=c.operation!='store'; arg=c.operation!='load'
    if lang=='rust':
        ty='AtomicU'+str(c.width); params=f'p: &{ty}'+(f', v: {t}' if arg else '');r=f' -> {t}' if ret else ''
        code=f'use core::sync::atomic::{{{ty}, Ordering}};\npub fn {name}({params}){r} {{ p.{"swap" if c.operation=="exchange" else c.operation}('+('v, ' if arg else '')+f'Ordering::{rt})'+('' if ret else ';')+' }\n'
    elif lang=='cpp':
        code='#include <atomic>\n#include <cstdint>\n'+f'{"std::"+native if ret else "void"} {name}(std::atomic<std::{native}>& p'+(f', std::{native} v' if arg else '')+') { '+('return ' if ret else '')+f'p.{c.operation}('+('v, ' if arg else '')+f'std::{ct}); }}\n'
    else:
        code='#include <stdatomic.h>\n#include <stdint.h>\n'+f'{native if ret else "void"} {name}(_Atomic({native}) *p'+(f', {native} v' if arg else '')+') { '+('return ' if ret else '')+f'atomic_{c.operation}_explicit(p, '+('v, ' if arg else '')+f'{ct}); }}\n'
    return {'code':code,'status':'CONDITIONAL_ATOMIC_LOWERING','proof':False,'requirements':['Source and target atomic objects initialized and accessed exclusively under the respective language memory model','Object lifetime, alignment, aliasing and target atomic width established','No cross-language atomic object layout equivalence assumed','Only listed unsigned operations; no compare-exchange, fences, dependency ordering or whole-program concurrency proof']}
