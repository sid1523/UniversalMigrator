"""Opt-in GitHub corpus discovery; pins commit IDs, never executes repository code.
A discovery manifest is not a downloaded or scanned corpus.
"""
import argparse
import json
import os
import re
from pathlib import Path
from urllib.error import URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

LANGUAGES={'c':'C','cpp':'C++','rust':'Rust','java':'Java','csharp':'C#','python':'Python'}


_MAX_API_BYTES = 16 * 1024 * 1024


def get_json(path, token=None):
    if not isinstance(path, str) or not path.startswith('/') or path.startswith('//') or '@' in path.split('?', 1)[0]:
        raise ValueError(f'invalid GitHub API path: {path!r}')
    headers={'Accept':'application/vnd.github+json','User-Agent':'migrator-corpus-discovery','X-GitHub-Api-Version':'2022-11-28'}
    if token: headers['Authorization']='Bearer '+token
    with urlopen(Request('https://api.github.com'+path,headers=headers),timeout=15) as response:
        raw = response.read(_MAX_API_BYTES + 1)
        if len(raw) > _MAX_API_BYTES:
            raise ValueError('GitHub API response exceeds size limit')
        return json.loads(raw.decode('utf-8'))


def collect(count=200, *, request=get_json, token=None):
    if not 1<=count<=1000: raise ValueError('count must be 1..1000')
    entries, errors, stats = [], [], {}
    for lang, label in LANGUAGES.items():
        found, seen, pages = 0, set(), 0
        try:
            for page in range(1,11):
                if found>=count: break
                query=urlencode({'q':f'language:{label} fork:false archived:false','sort':'stars','order':'desc','per_page':100,'page':page})
                payload=request('/search/repositories?'+query,token)
                pages+=1
                if not payload['items']: break
                for repo in payload['items']:
                    if found>=count: break
                    name=repo['full_name']
                    if name.lower() in seen or not re.fullmatch(r'[\w.-]+/[\w.-]+',name,re.ASCII) or any(p in ('.','..') for p in name.split('/')): continue
                    seen.add(name.lower())
                    if repo.get('language')!=label: continue
                    branch=quote(repo['default_branch'],safe='')
                    rev=request('/repos/'+name+'/commits/'+branch,token)['sha']
                    if not re.fullmatch(r'[0-9a-f]{40}',rev): raise ValueError('invalid revision')
                    entries.append({'language':lang,'repo':name,'commit':rev,'license':(repo.get('license') or {}).get('spdx_id'),'stars':repo.get('stargazers_count'),'archive_url':f'https://codeload.github.com/{name}/zip/{rev}','archive_sha256':None,'status':'PINNED_NOT_DOWNLOADED'})
                    found+=1
        except (OSError,URLError,ValueError,KeyError) as e:
            errors.append({'language':lang,'error':str(e)[:400]})
        stats[lang]={'target':count,'pinned':found,'pages':pages,'downloaded':0}
    return {'schema':1,'selection':'GitHub top stars, nonfork, nonarchived, primary-language verified; popularity bias', 'entries':entries,'counts':stats,'errors':errors,'complete':all(x['pinned']==count for x in stats.values())}


def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);p.add_argument('--count',type=int,default=200);p.add_argument('--cache',type=Path);p.add_argument('--resume',type=Path);p.add_argument('--network',action='store_true',required=True);a=p.parse_args(argv)
    if a.resume:
        if not a.cache: p.error('--resume requires --cache')
        from compiler_pipeline.corpus_archives import identity
        from universal_migrator.io import load_manifest
        result=load_manifest(a.resume); seen=set()
        for entry in result['entries']:
            name,rev=identity(entry); key=(name.lower(),rev)
            if key in seen or entry['language'] not in LANGUAGES: p.error('invalid or duplicate manifest identity')
            seen.add(key)
        for counts in result['counts'].values(): counts['downloaded']=0
    else:
        result=collect(a.count,token=os.environ.get('GITHUB_TOKEN'))
    if a.cache:
        import zipfile

        from compiler_pipeline.corpus_archives import download
        for entry in result['entries']:
            try:
                _,digest=download(entry,a.cache)
                entry.update(archive_sha256=digest,status='DOWNLOADED')
                result['counts'][entry['language']]['downloaded']+=1
            except (OSError,URLError,ValueError,zipfile.BadZipFile) as error:
                result['errors'].append({'repo':entry['repo'],'error':str(error)[:400]})
        result['download_complete']=all(x['downloaded']==x['target'] for x in result['counts'].values())
    with a.output.open('x') as f: json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps(result['counts']))
    return 0 if result['complete'] and result.get('download_complete',True) else 2

if __name__=='__main__': raise SystemExit(main())
