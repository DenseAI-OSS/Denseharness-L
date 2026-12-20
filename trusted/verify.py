from common import *
def revisions():
    files=sorted((EV/'revisions').glob('*.json'))
    for f in files:
        if filehash(f)!=f.stem or dump(tree(f.with_suffix('')))!=f.read_bytes():raise RuntimeError(f)
    return len(files)
def session(d):
    tip=verify(d);cmd={};shown=set()
    for e in map(json.loads,(d/'events.jsonl').open()):
        if e['event']=='command':cmd[e['n']]=e
        elif e['event']=='return':
            n=e['id'];c=d/f'command-{n}'
            if filehash(c/'access.strace')!=e['access'] or filehash(c/'raw.bin')!=e['raw']:raise ValueError('raw trace mismatch')
            if not (EV/'revisions'/cmd[n]['revision']).is_dir():raise ValueError('missing revision')
            shown.add(n)
    if shown!=set(cmd):raise ValueError('incomplete command')
    return tip
def check_all():
    if not (EV/'sessions.jsonl').exists():
        assert not list(EV.rglob('events.jsonl'));return
    tips={x['session']:x['tip'] for x in map(json.loads,(EV/'sessions.jsonl').open())}
    found=set()
    for p in EV.rglob('events.jsonl'):
        if not (p.parent/'tip.sha256').exists() and ('revisions' in p.parts or 'export' in p.parts or 'packets' in p.parts):continue
        d=p.parent;key=str(d.relative_to(EV))
        if session(d)!=tips.get(key):raise RuntimeError('session not anchored '+key)
        found.add(key)
    if found!=set(tips):raise RuntimeError('missing session')
    print('Sessions checked',len(found),'revisions',revisions())
if __name__=='__main__':check_all()
