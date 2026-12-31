"""Opt-in persistent parse-fact cache for a trusted local cache directory.

No pickles or executable objects. Binding and graph resolution always rerun.
Cache files are not authentication artifacts and are never used by handoff.
"""
import hashlib
import json
import sqlite3
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .sources import ParseCache


def parser_identity():
    h=hashlib.sha256()
    for name in ('sources.py','python_bindings.py','cache.py'):
        h.update(Path(__file__).with_name(name).read_bytes())
    try: h.update(version('Pygments').encode())
    except PackageNotFoundError: h.update(b'no-pygments')
    h.update(sys.version.encode())
    return h.hexdigest()


class PersistentParseCache(ParseCache):
    def __init__(self,path,*,max_disk_bytes=128*1024*1024,max_bytes=32*1024*1024):
        super().__init__(max_bytes)
        if max_disk_bytes<1024*1024: raise ValueError('persistent cache budget must be >= 1 MiB')
        self.path=Path(path)
        if self.path.is_symlink() or (self.path.exists() and not self.path.is_file()): raise ValueError('cache must be a regular file')
        if self.path.exists() and self.path.stat().st_size>max_disk_bytes: raise ValueError('cache exceeds configured disk budget')
        self.disk_hits=0; self.disk_writes=0; self.disk_rejections=0; self.identity=parser_identity()
        self.db=sqlite3.connect(str(self.path),timeout=5)
        try:
            self.db.execute('PRAGMA trusted_schema=OFF')
            self.db.execute('PRAGMA journal_mode=DELETE')
            page_size=self.db.execute('PRAGMA page_size').fetchone()[0]
            self.db.execute(f'PRAGMA max_page_count={max_disk_bytes//page_size}')
            self.db.execute('CREATE TABLE IF NOT EXISTS parse_facts (key TEXT PRIMARY KEY, payload BLOB NOT NULL, digest TEXT NOT NULL) WITHOUT ROWID')
            self.db.commit()
        except BaseException:
            self.db.close(); raise
    def __enter__(self): return self
    def __exit__(self,*args): self.db.close()
    def parse(self,lang,data):
        key=(lang,hashlib.sha256(data).hexdigest())
        if key in self.values: return super().parse(lang,data)
        disk_key=':'.join((self.identity,*key))
        try:
            row=self.db.execute('SELECT payload,digest FROM parse_facts WHERE key=? AND length(payload)<=?',(disk_key,8*1024*1024)).fetchone()
        except sqlite3.OperationalError as exc:
            if (getattr(exc,'sqlite_errorcode',0) or 0)&255 not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED): raise
            self.disk_rejections+=1
            return super().parse(lang,data)
        if row:
            payload,digest=row
            try:
                if not isinstance(payload,bytes) or hashlib.sha256(payload).hexdigest()!=digest: raise ValueError('checksum')
                facts=json.loads(payload)
                if not isinstance(facts,dict) or not all(isinstance(facts.get(k),list) for k in ('imports','symbols','calls','flags')) or not isinstance(facts.get('entry'),bool) or facts.get('parser')!=('python-ast' if lang=='python' else 'lexical-candidate'): raise ValueError('shape')
                if lang=='python' and not isinstance(facts.get('binding_facts'),dict): raise ValueError('missing Python bindings')
            except (ValueError,TypeError,RecursionError): self.disk_rejections+=1
            else:
                self.disk_hits+=1; self.hits+=1; self._remember(key,facts,len(data)); return facts
        facts=super().parse(lang,data); payload=json.dumps(facts,sort_keys=True,separators=(',',':')).encode()
        if len(payload)<=8*1024*1024:
            try:
                with self.db: self.db.execute('INSERT OR REPLACE INTO parse_facts VALUES (?,?,?)',(disk_key,payload,hashlib.sha256(payload).hexdigest()))
                self.disk_writes+=1
            except sqlite3.OperationalError as exc:
                # A full/busy optional cache must not alter analysis results.
                if (getattr(exc,'sqlite_errorcode',0) or 0)&255 not in (sqlite3.SQLITE_FULL,sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED): raise
                self.disk_rejections+=1
        return facts
