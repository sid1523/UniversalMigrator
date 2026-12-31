"""Shared catalog-backed fragment lowering for C, C++ and Rust.

Language inventories are data in adapter_catalogs; each adapter owns an instance.
This compatibility layer is distinct from the strict semantic IR and must not
be confused with a source-language equivalence proof.
"""
from __future__ import annotations

import copy
import re
from importlib import import_module
from string import Formatter
from types import MethodType
from typing import Any, Mapping, NoReturn, Sequence

try:
    from . import semantic_core as semantic
except ImportError:
    import compiler_pipeline.native.semantic_core as semantic

SCHEMA_VERSION = '1.0'
type_builtin = type
_C_ARRAY_TYPE_RE = re.compile(r'([^\[]+)((?:\s*\[\s*\d+\s*\])+)')
_C_ARRAY_EXTENT_RE = re.compile(r'\[\s*(\d+)\s*\]')
_WS_RE = re.compile(r'\s+')
_IDENT_RE = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
_DIGITS_RE = re.compile(r'\d+')
_RUST_LT_PREFIX_RE = re.compile(r"^('[A-Za-z_][A-Za-z_0-9]*)\s+")
_RUST_LT_RE = re.compile(r"'[A-Za-z_][A-Za-z_0-9]*")
_PRIMITIVE_ATTR_TYPES = (str, int, float, bool, type(None))


class Adapter:
    def __init__(self, error_type, *, language, standard, types, type_aliases,
                 generic_aliases, profile_aliases, operations, modules, semantics, keywords):
        self.error_type = error_type
        self.LANGUAGE = language
        self.STANDARD = standard
        self.TYPES = types
        self.TYPE_ALIASES = type_aliases
        self.GENERIC_ALIASES = generic_aliases
        self.PROFILE_ALIASES = profile_aliases
        self.OPERATIONS = operations
        self.MODULES = modules
        self.SEMANTICS = semantics
        self.KEYWORDS = keywords

    def _fail(self, message: str) -> NoReturn:
        raise self.error_type(f'{self.LANGUAGE}: {message}')


    def _result(self, code: str, imports=(), requirements=(), notes=(), fidelity='exact') -> dict:
        return {'code': code, 'imports': sorted(set(imports)),
                'requirements': list(dict.fromkeys(requirements)),
                'notes': list(dict.fromkeys(notes)), 'fidelity': fidelity}


    def _combine(self, code: str, parts=(), imports=(), requirements=(), notes=(), fidelity='exact') -> dict:
        p = list(parts)
        return self._result(code, [*imports, *(x for v in p for x in v['imports'])],
                       [*requirements, *(x for v in p for x in v['requirements'])],
                       [*notes, *(x for v in p for x in v['notes'])],
                       'conditional' if fidelity == 'conditional' or any(v['fidelity'] == 'conditional' for v in p) else 'exact')


    def _checked(self, result: dict, strict: bool, acknowledged: Sequence[str]) -> dict:
        remaining = set(result['requirements']) - set(acknowledged)
        if strict and remaining:
            self._fail('unproven requirements: ' + ', '.join(sorted(remaining)))
        return result


    def _normalize(self, text: str) -> str:
        return _WS_RE.sub(' ', text.strip())


    def _ident(self, name: str) -> str:
        if not isinstance(name, str) or not _IDENT_RE.fullmatch(name):
            self._fail(f'invalid identifier {name!r}')
        if name in self.KEYWORDS or (self.LANGUAGE != 'rust' and name.startswith('__')) or name == '_':
            self._fail(f'reserved identifier {name!r}; rename in semantic IR')
        return name


    def _expression(self, value: str) -> str:
        if not isinstance(value, str) or not value.strip() or '\x00' in value:
            self._fail('expected a nonempty target-language expression')
        return value


    def _split(self, text: str, delimiter=',') -> list[str]:
        """Split balanced type arguments; not a lexer for arbitrary expressions."""
        stack, start, out = [], 0, []
        pairs = {'<': '>', '[': ']', '(': ')'}
        for i, ch in enumerate(text):
            if ch in pairs:
                stack.append(pairs[ch])
            elif ch in '>] )'.replace(' ', ''):
                if not stack or stack.pop() != ch:
                    self._fail(f'unbalanced type syntax: {text!r}')
            elif ch == delimiter and not stack:
                out.append(text[start:i].strip()); start = i + 1
        if stack:
            self._fail(f'unbalanced type syntax: {text!r}')
        out.append(text[start:].strip())
        return out


    def type_ref(self, id: str, *args: Mapping[str, Any] | str, **attributes: Any) -> dict:
        """Construct a canonical type, e.g. type_ref('vector', 'i32')."""
        if not isinstance(id, str) or not id or 'id' in attributes or 'args' in attributes:
            self._fail('invalid type id or attributes')
        return {'id': id, 'args': [self._type(a) for a in args], **attributes}


    def _type(self, value) -> dict:
        if isinstance(value, str):
            return {'id': value, 'args': []}
        if not isinstance(value, Mapping) or not isinstance(value.get('id'), str):
            self._fail(f'invalid canonical type {value!r}')
        args = value.get('args', [])
        if not isinstance(args, (list, tuple)):
            self._fail('type args must be a list or tuple')
        copied_args = [self._type(a) for a in args]
        if all(type(v) in _PRIMITIVE_ATTR_TYPES for k, v in value.items() if k != 'args'):
            out = dict(value)
            out['args'] = copied_args
            return out
        return {**copy.deepcopy(dict(value)), 'args': copied_args}


    def _entry_type(self, text: str, profile: str) -> dict | None:
        if text in self.TYPE_ALIASES:
            return self._type(self.TYPE_ALIASES[text])
        if text in self.PROFILE_ALIASES.get(profile, {}):
            return self._type(self.PROFILE_ALIASES[profile][text])
        return None


    def parse_type(self, spelling: str, *, profile: str = 'portable') -> dict:
        """Resolve common native type spellings, nested generics and simple arrays.

        C/C++ integer ABI-dependent aliases need an explicit LP64, LLP64 or ILP32 profile.
        User-defined types must be resolved in the frontend; no guessing by name.
        C/C++ function pointers and complex declarators belong in the frontend IR.
        """
        if profile not in self.PROFILE_ALIASES:
            self._fail(f'unknown ABI profile {profile!r}')
        if not isinstance(spelling, str):
            self._fail('type spelling must be a string')
        s = self._normalize(spelling)
        direct = self._entry_type(s, profile)
        if direct is not None:
            return direct
        if self.LANGUAGE == 'rust':
            if s.startswith('&'):
                body = s[1:].strip(); lifetime = None
                m = _RUST_LT_PREFIX_RE.match(body)
                if m:
                    lifetime = m.group(1); body = body[m.end():]
                mutable = body.startswith('mut ')
                if mutable: body = body[4:].strip()
                inner = self.parse_type(body, profile=profile)
                return self.type_ref('borrow_mut' if mutable else 'borrow_shared', inner,
                                **({'lifetime': lifetime} if lifetime else {}))
            for prefix, id in (('*const ', 'ptr_const'), ('*mut ', 'ptr_mut')):
                if s.startswith(prefix): return self.type_ref(id, self.parse_type(s[len(prefix):], profile=profile))
            if s.startswith('[') and s.endswith(']'):
                parts = self._split(s[1:-1], ';')
                if len(parts) == 1: return self.type_ref('slice', self.parse_type(parts[0], profile=profile))
                if len(parts) == 2 and _DIGITS_RE.fullmatch(parts[1]):
                    return self.type_ref('array', self.parse_type(parts[0], profile=profile), extent=int(parts[1]))
                self._fail('array extent must be a resolved nonnegative integer')
            if s.startswith('(') and s.endswith(')'):
                parts = self._split(s[1:-1]); trailing = parts[-1] == ''
                if trailing: parts.pop()
                if len(parts) == 1 and not trailing: return self.parse_type(parts[0], profile=profile)
                return self.type_ref('tuple', *(self.parse_type(p, profile=profile) for p in parts))
        else:
            m = _C_ARRAY_TYPE_RE.fullmatch(s)
            if m:
                inner = self.parse_type(m[1], profile=profile)
                for extent in reversed(_C_ARRAY_EXTENT_RE.findall(m[2])):
                    inner = self.type_ref('array', inner, extent=int(extent))
                return inner
            if self.LANGUAGE == 'cpp' and s.endswith('&&'):
                return self.type_ref('cpp_rvalue_ref', self.parse_type(s[:-2], profile=profile))
            if self.LANGUAGE == 'cpp' and s.endswith('&'):
                return self.type_ref('cpp_lvalue_ref', self.parse_type(s[:-1], profile=profile))
            if s.endswith('*'):
                body = s[:-1].strip()
                const = False
                if body.startswith('const ') and len(self._split(body,'*')) == 1:
                    const = True; body = body[6:]
                elif body.endswith(' const'):
                    const = True; body = body[:-6]
                inner = self.type_ref('c_void') if body.strip() == 'void' else self.parse_type(body, profile=profile)
                return self.type_ref('ptr_const' if const else 'ptr_mut', inner)
            if s.startswith('const ') and len(self._split(s,'*')) == 1:
                return self.type_ref('qualified_const', self.parse_type(s[6:], profile=profile))
            if s.endswith(' const'):
                return self.type_ref('qualified_const', self.parse_type(s[:-6], profile=profile))
        if '<' in s and s.endswith('>'):
            head, tail = s.split('<', 1); head = head.strip()
            spec = self.GENERIC_ALIASES.get(head)
            if spec:
                args = self._split(tail[:-1]); id, arity = spec
                if arity == -1:
                    if args == ['']: args = []
                elif len(args) != arity: self._fail(f'{head} expects {arity} default-policy type arguments')
                if id in ('array', 'cpp_array'):
                    if not _DIGITS_RE.fullmatch(args[1]): self._fail('array extent must be an integer')
                    return self.type_ref(id, self.parse_type(args[0], profile=profile), extent=int(args[1]))
                return self.type_ref(id, *(self.parse_type(a, profile=profile) for a in args))
        self._fail(f'unknown or unsupported type spelling {s!r} under {profile}; resolve aliases in frontend')


    def _render_type(self, value: Mapping[str, Any] | str) -> dict:
        t = self._type(value); id = t['id']; args = t['args']
        spec = self.TYPES.get(id)
        if spec is None: self._fail(f'no native lowering for canonical type {id!r}; explicit compatibility rule required')
        if len(args) not in spec['arity']:
            self._fail(f'{id} expects type argument count in {spec["arity"]}')
        allowed = {'id', 'args'} | set(spec.get('attributes', ()))
        if set(t) - allowed: self._fail(f'unsupported type attributes for {id}: {sorted(set(t)-allowed)}')
        if id == 'named':
            name = self._ident(t.get('name', ''))
            return self._result(name, requirements=spec['requirements'], notes=spec['notes'], fidelity='conditional')
        if id in ('array','cpp_array'):
            n = t.get('extent')
            if type(n) is not int or n < 0 or (self.LANGUAGE != 'rust' and id == 'array' and n == 0):
                self._fail('invalid fixed array extent for native representation')
        # Native C-style arrays need a declarator, not a type fragment. Refuse nested
        # declarators that would otherwise have different pointer/array precedence.
        if self.LANGUAGE != 'rust' and id == 'array':
            self._fail('native array requires declare_variable(); use cpp_array for std::array')
        if self.LANGUAGE != 'rust' and any(a['id'] == 'array' for a in args):
            self._fail('nested C-style array declarator requires a frontend-specific lowering')
        if any(a['id'] == 'unit' for a in args) and self.LANGUAGE != 'rust':
            if id not in ('ptr_mut', 'ptr_const', 'qualified_const'):
                self._fail('void is not a native value type')
        if id in ('ptr_mut','ptr_const') and args[0]['id'] in ('cpp_lvalue_ref','cpp_rvalue_ref'):
            self._fail('cannot form pointer to reference')
        if id == 'ptr_mut' and self.LANGUAGE != 'rust' and args[0]['id'] == 'qualified_const':
            self._fail('normalize const pointee to ptr_const in IR')
        if id in ('ptr_const','qualified_const') and args[0]['id'] == 'qualified_const':
            self._fail('duplicate const qualification; normalize in IR')
        if id in ('ptr_const','qualified_const') and self.LANGUAGE != 'rust' and args[0]['id'] in ('ptr_const','ptr_mut'):
            # const applied to pointer object, not to its pointee
            inner = self._render_type(args[0]); code = inner['code'] + ' const' + (' *' if id == 'ptr_const' else '')
            return self._combine(code, [inner], spec['imports'], spec['requirements'], spec['notes'], spec['fidelity'])
        if self.LANGUAGE == 'rust' and id in ('ptr_mut','ptr_const') and args[0]['id'] == 'unit':
            self._fail('use c_void for C-compatible void pointers, not Rust unit')
        if self.LANGUAGE == 'rust' and id in ('borrow_shared','borrow_mut'):
            lt = t.get('lifetime', '')
            if not isinstance(lt,str) or (lt and not _RUST_LT_RE.fullmatch(lt)):
                self._fail('invalid lifetime')
        else: lt = ''
        children = [self._render_type(a) for a in args]
        vals = {f'T{i}': v['code'] for i,v in enumerate(children)}
        vals.update(extent=t.get('extent'), lifetime=(lt+' ') if lt else '',
                    items=', '.join(v['code'] for v in children) + (',' if len(children)==1 and self.LANGUAGE=='rust' else ''))
        code = spec['template'].format(**vals)
        return self._combine(code, children, spec['imports'], spec['requirements'], spec['notes'], spec['fidelity'])


    def lower_type(self, value: Mapping[str, Any] | str, *, strict=False, acknowledged=()) -> dict:
        return self._checked(self._render_type(value), strict, acknowledged)


    def migrate_type(self, spelling: str, target, *, profile='portable', strict=True, acknowledged=()) -> dict:
        """Parse a source type and lower via another adapter implementing this contract."""
        self._target(target)
        value = self.parse_type(spelling, profile=profile)
        result = target.lower_type(value, strict=False)
        def source_requirements(t):
            spec = self.TYPES[t['id']]
            return spec['requirements'] + [r for a in t['args'] for r in source_requirements(a)]
        result['requirements'] = list(dict.fromkeys(source_requirements(value) + result['requirements']))
        if profile != 'portable' and self.LANGUAGE != 'rust':
            result['requirements'].append('source_abi_profile_verified')
        if result['requirements']: result['fidelity'] = 'conditional'
        return self._checked({**result, 'canonical_type': value, 'source_language': self.LANGUAGE, 'target_language': target.LANGUAGE}, strict, acknowledged)


    def _target(self, target) -> None:
        if getattr(target, 'SCHEMA_VERSION', None) != SCHEMA_VERSION or not hasattr(target, 'LANGUAGE'):
            self._fail('incompatible target adapter contract')


    def declare_variable(self, name: str, type: Mapping[str, Any] | str, *, initializer: str | None = None,
                         mutable: bool = True, storage: str = 'local', strict=False, acknowledged=()) -> dict:
        """Emit a declaration. Initializer is ALREADY lowered to target expression syntax.
        mutable describes rebinding, not pointee mutation. Only local and static storage
        are supported here; static initialization must obey target constant rules.
        """
        name = self._ident(name); t = self._type(type); req = []; notes = []
        if storage not in ('local','static'): self._fail('unsupported variable storage class')
        if initializer is not None: initializer = self._expression(initializer)
        if self.LANGUAGE == 'rust':
            v = self._render_type(t)
            if t['id'] in ('slice','str_slice','rust_path','c_void','c_file'): self._fail('unsized Rust local/static; use a borrow or owning type')
            if storage == 'static':
                if initializer is None: self._fail('Rust static requires initializer')
                if mutable: self._fail('mutable Rust static requires explicit synchronization/unsafe policy')
                req += ['initializer_is_rust_const_expression','static_type_is_sync']
                prefix = 'static '
            else:
                prefix = 'let mut ' if mutable else 'let '
                if initializer is None: req += ['definite_assignment_before_read']
            code = f'{prefix}{name}: {v["code"]}' + (f' = {initializer}' if initializer is not None else '') + ';'
        else:
            if t['id'] in ('unit','c_void','c_file'): self._fail('void or opaque variable is invalid')
            suffix = ''; base = t
            while base['id'] == 'array':
                n = base.get('extent')
                if len(base['args']) != 1 or type_builtin(n) is not int or n <= 0: self._fail('invalid native array extent')
                suffix += f'[{n}]'; base = base['args'][0]
                req += ['array_layout_and_copy_semantics_preserved']
            if base['id'] in ('unit','c_void','c_file'): self._fail('array of void or opaque type is invalid')
            v = self._render_type(base); ty = v['code']
            if not mutable:
                if base['id'] in ('cpp_lvalue_ref','cpp_rvalue_ref'): self._fail('reference rebinding is already prohibited; express referent constness in type')
                if initializer is None: self._fail('immutable variable requires initializer')
                if base['id'] != 'qualified_const': ty = (ty+' const') if base['id'] in ('ptr_mut','ptr_const') else ('const '+ty)
            if storage == 'static' and self.LANGUAGE == 'c' and initializer is not None: req += ['initializer_is_c_static_constant']
            if initializer is None and storage == 'local': req += ['definite_assignment_before_read']
            if self.LANGUAGE == 'cpp' and base['id'] in ('cpp_lvalue_ref','cpp_rvalue_ref') and initializer is None: self._fail('reference requires initializer')
            code = ('static ' if storage=='static' else '') + f'{ty} {name}{suffix}' + (f' = {initializer}' if initializer is not None else '') + ';'
        return self._checked(self._combine(code,[v],requirements=req,notes=notes,fidelity='conditional' if req else 'exact'),strict,acknowledged)

    # Alias because the public API intentionally accepts the keyword argument `type`.


    def declare_function(self, name: str, parameters: Sequence[Mapping[str, Any]], returns: Mapping[str, Any] | str = 'unit',
                         *, body: str | None = None, visibility: str = 'internal', strict=False, acknowledged=()) -> dict:
        """Emit a simple function definition or C/C++ prototype, not a body translator.
        Parameters: {'name': 'x', 'type': 'i32', 'mutable': False (Rust only)}.
        Body is target-language statements. No overload, ABI or exception inference.
        """
        name = self._ident(name); r = self._type(returns); ret = self._render_type(r); parts = [ret]; ps=[]; names=set(); req=[]
        if visibility not in ('internal','public'): self._fail('invalid visibility')
        if r['id'] in ('c_void','c_file','slice','str_slice','rust_path'): self._fail('opaque or unsized return type')
        if body is not None and not isinstance(body,str): self._fail('body must be target source text')
        if self.LANGUAGE == 'rust' and body is None: self._fail('Rust free functions require a body; extern declarations need a separate ABI rule')
        if self.LANGUAGE != 'rust' and name == 'main': req += ['native_int_is_i32']
        if self.LANGUAGE != 'rust' and name == 'main' and r['id'] != 'i32': self._fail('C/C++ main must return int; use canonical i32 with verified ABI')
        if self.LANGUAGE != 'rust' and name == 'main' and parameters: self._fail('parameterized main requires explicit entrypoint adapter')
        if self.LANGUAGE == 'rust' and name == 'main' and (parameters or r['id'] != 'unit'): self._fail('Rust main signature requires a separate entrypoint adapter')
        for p in parameters:
            n = self._ident(p['name']); t = self._type(p['type'])
            if n in names: self._fail(f'duplicate parameter {n}')
            names.add(n)
            if (t['id'] in ('unit','c_void','c_file') and self.LANGUAGE != 'rust') or (self.LANGUAGE=='rust' and t['id'] in ('slice','str_slice','rust_path','c_void','c_file')): self._fail('void, opaque or unsized parameter is invalid')
            v = self._render_type(t); parts.append(v)
            if self.LANGUAGE == 'rust': ps.append(('mut ' if p.get('mutable',False) else '') + f'{n}: {v["code"]}')
            else: ps.append(f'{v["code"]} {n}')
        if self.LANGUAGE == 'rust':
            signature = ('pub ' if visibility=='public' else '') + f'fn {name}({", ".join(ps)})' + ('' if r['id']=='unit' else f' -> {ret["code"]}')
        else:
            signature = ('static ' if visibility=='internal' and name!='main' else '') + f'{"int" if name=="main" else ret["code"]} {name}({", ".join(ps) or ("void" if self.LANGUAGE=="c" else "")})'
        if body is None: code = signature + ';'
        else: code = signature + ' {\n' + '\n'.join('    '+line if line else '' for line in body.splitlines()) + '\n}'
        return self._checked(self._combine(code,parts,requirements=req),strict,acknowledged)


    def declare_record(self, name: str, fields: Sequence[Mapping[str, Any]], *, visibility='public',
                       repr_c=False, strict=False, acknowledged=()) -> dict:
        """Define a plain record. No inheritance, methods, packing or bitfields.
        Each field contains a name and canonical type. Named dependencies must be
        topologically ordered by the frontend, with explicit forward declarations if needed.
        """
        name = self._ident(name)
        if visibility not in ('internal','public'): self._fail('invalid visibility')
        if not fields and self.LANGUAGE == 'c': self._fail('C17 does not support empty structs')
        parts=[]; lines=[]; seen=set()
        for field in fields:
            n = self._ident(field['name']); t = self._type(field['type'])
            if n in seen: self._fail(f'duplicate field {n}')
            seen.add(n)
            if t['id'] in ('unit','c_void','c_file','str_slice','slice','rust_path','cpp_lvalue_ref','cpp_rvalue_ref'):
                self._fail('field needs a sized, supported value type; use explicit pointer/borrow or record lowering')
            if self.LANGUAGE == 'rust':
                v = self._render_type(t); lines.append(('pub ' if visibility=='public' else '')+f'{n}: {v["code"]},')
            else:
                v = self.declare_variable(n,t,mutable=True)
                # A member declaration does not itself read an uninitialized value.
                v['requirements'] = [r for r in v['requirements'] if r != 'definite_assignment_before_read']
                v['fidelity'] = 'conditional' if v['requirements'] else 'exact'
                lines.append(v['code'])
            parts.append(v)
        body = '\n'.join('    '+line for line in lines)
        if self.LANGUAGE == 'rust': code = ('#[repr(C)]\n' if repr_c else '')+('pub ' if visibility=='public' else '')+f'struct {name} {{\n{body}\n}}'
        elif self.LANGUAGE == 'c': code = f'typedef struct {name} {{\n{body}\n}} {name};'
        else: code = f'struct {name} {{\n{body}\n}};'
        req=['record_field_layout_and_value_semantics_preserved']
        if repr_c: req += ['record_fields_and_target_abi_are_c_compatible']
        return self._checked(self._combine(code,parts,requirements=req,fidelity='conditional'),strict,acknowledged)


    def declare_enum(self, name: str, members: Mapping[str,int], *, representation='i32',
                     visibility='public', strict=False, acknowledged=()) -> dict:
        """Emit integer-valued enums. A Rust enum is closed; C/C++ may carry other
        integer values. The closed-domain proof is mandatory for cross-language use.
        C enumerators must fit native int and the C enum ABI is implementation-defined.
        """
        name=self._ident(name)
        if visibility not in ('public','internal') or not members: self._fail('enum needs members and valid visibility')
        if representation not in ('i8','i16','i32','i64','u8','u16','u32','u64'): self._fail('invalid enum integer representation')
        bits=int(representation[1:]); lo=-(1<<(bits-1)) if representation[0]=='i' else 0; hi=(1<<(bits-(representation[0]=='i')))-1
        vals=[]; seen=set()
        for n,v in members.items():
            n=self._ident(n)
            if type_builtin(v) is not int or not lo<=v<=hi: self._fail('enum discriminant outside declared range')
            if self.LANGUAGE=='rust' and v in seen: self._fail('Rust enum discriminants must be unique')
            seen.add(v); vals.append(f'    {n} = {v},')
        body='\n'.join(vals); req=['enum_value_domain_and_discriminants_preserved']
        if self.LANGUAGE=='c':
            if representation!='i32': self._fail('C17 enum underlying type is not explicitly selectable')
            req += ['native_int_is_i32','c_enum_representation_verified','c_enumerator_names_do_not_collide']
            code=f'typedef enum {name} {{\n{body}\n}} {name};'; parts=[]
        elif self.LANGUAGE=='cpp':
            v=self._render_type(representation); parts=[v]; code=f'enum class {name} : {v["code"]} {{\n{body}\n}};'; req+=['scoped_enumerator_uses_rewritten']
        else:
            parts=[]; code=f'#[repr({representation})]\n'+('pub ' if visibility=='public' else '')+f'enum {name} {{\n{body}\n}}'; req+=['all_values_are_declared_unique_variants']
        return self._checked(self._combine(code,parts,requirements=req,fidelity='conditional'),strict,acknowledged)


    def declare_alias(self, name: str, value: Mapping[str, Any] | str, *, visibility='public', strict=False, acknowledged=()) -> dict:
        """A transparent type alias, not a new nominal type."""
        name=self._ident(name); v=self._render_type(value)
        if visibility not in ('public','internal'): self._fail('invalid visibility')
        if self.LANGUAGE=='c': code=f'typedef {v["code"]} {name};'
        elif self.LANGUAGE=='cpp': code=f'using {name} = {v["code"]};'
        else: code=('pub ' if visibility=='public' else '')+f'type {name} = {v["code"]};'
        return self._checked(self._combine(code,[v]),strict,acknowledged)


    def catalog(self) -> dict:
        """Deep-copyable and JSON-serializable inventory for semantic IR integration."""
        return copy.deepcopy({'schema_version': SCHEMA_VERSION,'language':self.LANGUAGE,'standard':self.STANDARD,
                              'types':self.TYPES,'type_aliases':self.TYPE_ALIASES,'generic_aliases':self.GENERIC_ALIASES,
                              'profile_aliases':self.PROFILE_ALIASES,'operations':self.OPERATIONS,'modules':self.MODULES,
                              'semantics':self.SEMANTICS,'keywords': sorted(self.KEYWORDS)})


    def capabilities(self) -> dict:
        return {'language':self.LANGUAGE,'standard':self.STANDARD,'schema_version':SCHEMA_VERSION,
                'types':len(self.TYPES),'operations':len(self.OPERATIONS),'modules':len(self.MODULES),
                'lowering': 'typed fragments; no full-program parser or ownership inference'}


    def lookup_symbol(self, symbol: str, *, module: str | None = None) -> list[dict]:
        """Return candidate semantic rules; frontend must resolve overloads and types."""
        return [copy.deepcopy({'id':id,**op}) for id,op in sorted(self.OPERATIONS.items())
                if symbol in op['symbols'] and (module is None or module in op['imports'])]


    def lookup_module(self, module: str) -> dict:
        if module not in self.MODULES: self._fail(f'unknown library module {module!r}')
        return copy.deepcopy({'name':module,**self.MODULES[module],
                              'operations':sorted(id for id,op in self.OPERATIONS.items() if module in op['imports'])})


    def emit_imports(self, imports: Sequence[str]) -> str:
        """Render only catalog-known modules. No package installation or I/O."""
        for module in imports:
            if module not in self.MODULES: self._fail(f'unknown import {module!r}')
        return '\n'.join(self.MODULES[m]['directive'] for m in sorted(set(imports)) if self.MODULES[m]['directive'])


    def emit_operation(self, id: str, arguments: Mapping[str, str], *, types: Mapping[str, Mapping | str] | None = None,
                       strict=False, acknowledged=()) -> dict:
        """Render one resolved semantic operation. Argument strings must be target syntax.

        Source expressions must be ANF-lowered (effect-free atoms) before substitution.
        `types` supplies canonical type parameters (e.g. {'T': 'i32'}).
        Templates never insert implicit semicolons except for statement-form rules.
        """
        op = self.OPERATIONS.get(id)
        if op is None: self._fail(f'operation {id!r} has no native rule; explicit compatibility runtime required')
        if not isinstance(arguments, Mapping) or set(arguments) != set(op['parameters']):
            self._fail(f'{id} expects named operands {op["parameters"]}')
        types = types or {}
        if set(types) != set(op['type_parameters']): self._fail(f'{id} expects type operands {op["type_parameters"]}')
        vals = {k:self._expression(v) for k,v in arguments.items()}
        # Group value expressions; Rust `mut` borrow/place contexts also accept parentheses.
        vals = {k:f'({v})' for k,v in vals.items()}
        lowered = {k:self._render_type(v) for k,v in types.items()}
        vals.update({k:v['code'] for k,v in lowered.items()})
        code = op['template'].format(**vals)
        out = self._combine(code,lowered.values(),op['imports'],op['requirements'],op['notes'],op['fidelity'])
        out.update(operation=id, form=op['form'], effect=op['effect'], return_contract=op['returns'])
        return self._checked(out,strict,acknowledged)


    def migrate_operation(self, id: str, target, arguments: Mapping[str,str], *, types=None, strict=True, acknowledged=()) -> dict:
        """Match exact semantic operation IDs, not API names. Never rewrites raw expressions.
        Both source and target preconditions must be proved in strict mode.
        """
        self._target(target)
        if id not in self.OPERATIONS: self._fail(f'unknown source operation {id!r}')
        source = self.OPERATIONS[id]
        # The source-side type operands may have already been handled by semantic analysis.
        catalog = target.catalog
        # Built-in catalogs already own canonical rules. Read one rule directly
        # while keeping the catalog protocol for independently supplied adapters.
        if isinstance(catalog, MethodType) and catalog.__func__ is Adapter.catalog:
            other = catalog.__self__.OPERATIONS.get(id)
        else:
            other = catalog()['operations'].get(id)
        if other is None: self._fail(f'{target.LANGUAGE} has no equivalent for {id!r}')
        for key in ('parameters','type_parameters','form','returns','effect'):
            if source[key] != other[key]: self._fail(f'incompatible semantic rule {id!r}: {key}')
        out = target.emit_operation(id,arguments,types=types,strict=False)
        out['requirements'] = list(dict.fromkeys(source['requirements'] + out['requirements']))
        out['notes'] = list(dict.fromkeys(source['notes'] + out['notes']))
        if source['fidelity'] == 'conditional': out['fidelity']='conditional'
        out.update(source_language=self.LANGUAGE,target_language=target.LANGUAGE)
        return self._checked(out,strict,acknowledged)


    def validate_catalog(self) -> None:
        for id,spec in self.TYPES.items():
            if any(m not in self.MODULES for m in spec['imports']): self._fail(f'unknown type import in {id}')
        for id,op in self.OPERATIONS.items():
            if any(m not in self.MODULES for m in op['imports']): self._fail(f'unknown operation import in {id}')
            placeholders={field for _,field,_,_ in Formatter().parse(op['template']) if field is not None}
            if placeholders != set(op['parameters']) | set(op['type_parameters']): self._fail(f'invalid placeholders in {id}: {placeholders}')
            if len(op['parameters']) != len(set(op['parameters'])): self._fail(f'duplicate operand in {id}')
        for alias,t in self.TYPE_ALIASES.items():
            if self._type(t)['id'] not in self.TYPES: self._fail(f'alias {alias} references missing type')
        for aliases in self.PROFILE_ALIASES.values():
            for alias,t in aliases.items():
                if self._type(t)['id'] not in self.TYPES: self._fail(f'profile alias {alias} references missing type')
        for alias,(id,arity) in self.GENERIC_ALIASES.items():
            if id not in self.TYPES: self._fail(f'generic alias {alias} references missing type')


class NativeAdapter(Adapter):
    """Shared public adapter behavior for C, C++ and Rust."""

    def semantic_profile(self, **kwargs):
        return semantic.SemanticProfile(self.LANGUAGE, **kwargs)

    def extract_scalar_functions(self, path, function_names, *, profile=None, **kwargs):
        profile = profile or self.semantic_profile()
        self._require_language(profile, self.LANGUAGE)
        if self.LANGUAGE == 'rust':
            try:
                from .rust_frontend import extract
            except ImportError:
                from compiler_pipeline.native.rust_frontend import extract
        else:
            extract = semantic.clang_extract
        return extract(path, profile, function_names, **kwargs)

    def extract_flow_functions(self, path, function_names, *, profile=None, **kwargs):
        profile = profile or self.semantic_profile()
        self._require_language(profile, self.LANGUAGE)
        if self.LANGUAGE == 'rust':
            from compiler_pipeline.native.rust_flow import extract
        else:
            from compiler_pipeline.native.flow_engine import extract
        return extract(path, profile, function_names, **kwargs)

    @staticmethod
    def _require_language(profile, language):
        if profile.language != language:
            raise semantic.SemanticError('PROFILE_LANGUAGE_MISMATCH', language)

    def migrate_semantic_function(self, function, target, *, target_profile=None, strict=True):
        self._require_language(function.source, self.LANGUAGE)
        self._target(target)
        profile = target_profile or target.semantic_profile()
        self._require_language(profile, target.LANGUAGE)
        return semantic.lower_function(function, profile, strict=strict)

    def migrate_flow_program(self, functions, target, *, target_profile=None):
        import compiler_pipeline.native.flow_engine as flow

        self._target(target)
        profile = target_profile or target.semantic_profile()
        self._require_language(profile, target.LANGUAGE)
        functions = tuple(functions)
        for function in functions:
            self._require_language(function.source, self.LANGUAGE)
        return flow.lower(flow.Program(functions), profile)

    def migrate_operation(self, id, target, arguments, *, types=None, strict=True, acknowledged=()):
        cross_language_integer = id.startswith('integer.') and target.LANGUAGE != self.LANGUAGE
        if cross_language_integer and strict:
            raise semantic.SemanticError(
                'TYPED_ARITHMETIC_REQUIRED',
                'use migrate_semantic_function with resolved operand types and source profile',
            )
        result = super().migrate_operation(id, target, arguments, types=types,
                                           strict=strict, acknowledged=acknowledged)
        if cross_language_integer:
            result['requirements'].append('typed_arithmetic_semantic_validation_required')
            result['fidelity'] = 'conditional'
        return result

    def capabilities(self):
        frontend = ('strict typed Rust subset; rustc validation by default' if self.LANGUAGE == 'rust'
                    else 'Clang JSON AST structured scalar subset')
        return {
            **super().capabilities(),
            'semantic_ir_version': semantic.IR_VERSION,
            'semantic_lowering': 'pure fixed-width scalar structured flow, interval-checked defined domain',
            'compiler_frontend': frontend,
        }


# Existing module-level names are bound eagerly so imports and introspection
# keep seeing the same methods for each language's adapter instance.
_ADAPTER_EXPORTS = (
    '_fail', '_result', '_combine', '_checked', '_normalize', '_ident',
    '_expression', '_split', 'type_ref', '_type', '_entry_type', 'parse_type',
    '_render_type', 'lower_type', 'migrate_type', '_target', 'declare_variable',
    'declare_function', 'declare_record', 'declare_enum', 'declare_alias',
    'catalog', 'capabilities', 'lookup_symbol', 'lookup_module', 'emit_imports',
    'emit_operation', 'validate_catalog', 'semantic_profile',
    'extract_scalar_functions', 'migrate_semantic_function', 'migrate_operation',
    'extract_flow_functions', 'migrate_flow_program',
)


def _adapter_api(adapter):
    return {name: getattr(adapter, name) for name in _ADAPTER_EXPORTS}


_CATALOG_ATTRS = (
    'LANGUAGE', 'STANDARD', 'TYPES', 'TYPE_ALIASES', 'GENERIC_ALIASES',
    'PROFILE_ALIASES', 'OPERATIONS', 'MODULES', 'SEMANTICS', 'KEYWORDS',
)
_ADAPTER_INSTANCES: dict[str, Adapter] = {}


def bind_native_adapter(module_globals, catalog_module, error_type):
    """Populate a native adapter module's public globals from a catalog module."""
    values = {attr: getattr(catalog_module, attr) for attr in _CATALOG_ATTRS}
    adapter = NativeAdapter(error_type, **{key.lower(): value for key, value in values.items()})
    module_globals.update(values)
    module_globals['_adapter'] = adapter
    module_globals['SEMANTIC_IR_VERSION'] = semantic.IR_VERSION
    module_globals['discover_project'] = semantic.discover_project
    module_globals.update(_adapter_api(adapter))
    return adapter


def get_adapter(language: str) -> Adapter:
    """Return a cached Adapter instance for any of the 6 supported languages."""
    cached = _ADAPTER_INSTANCES.get(language)
    if cached is not None:
        return cached
    if language not in ('python', 'c', 'cpp', 'java', 'rust', 'csharp'):
        raise ValueError(f'unsupported adapter language: {language!r}')
    prefix = f'{__package__}.' if __package__ else ''
    if language in ('c', 'cpp', 'rust'):
        # MigrationError is a ValueError subclass specific to each public module.
        return import_module(f'{prefix}{language}_adapter')._adapter
    mod = import_module(f'{prefix}{language}')
    inst = Adapter(ValueError, **{key.lower(): getattr(mod, key) for key in _CATALOG_ATTRS})
    _ADAPTER_INSTANCES[language] = inst
    return inst


def install_native_adapter(namespace, language):
    """Keep the standalone modules and command lines backed by one implementation."""
    package = namespace.get('__package__')
    catalog = import_module(f'.{language}' if package else f'adapter_catalogs.{language}', package)
    namespace.update(Adapter=Adapter, SCHEMA_VERSION=SCHEMA_VERSION, semantic=semantic,
                     _catalog=catalog, bind_native_adapter=bind_native_adapter)
    adapter = bind_native_adapter(namespace, catalog, namespace['MigrationError'])
    if namespace['__name__'] == '__main__':
        _adapter_cli(adapter, namespace['__doc__'])


def _adapter_cli(adapter, description):
    import argparse
    import json

    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('--catalog', action='store_true', help='print full machine-readable inventory')
    parser.add_argument('--type', help='resolve and lower native type spelling')
    parser.add_argument('--profile', default='portable', choices=sorted(adapter.PROFILE_ALIASES))
    args = parser.parse_args()
    adapter.validate_catalog()
    if args.catalog:
        result = adapter.catalog()
    elif args.type:
        result = adapter.lower_type(adapter.parse_type(args.type, profile=args.profile))
    else:
        result = adapter.capabilities()
    print(json.dumps(result, indent=2, sort_keys=True))
