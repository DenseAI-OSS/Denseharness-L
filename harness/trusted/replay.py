"""Append-only projection of developer-visible training evidence. No test ingestion."""
from common import *
from verify import session
import re

def verify_replay(d,deep=True):
    if d.is_symlink() or not re.fullmatch('[a-f0-9]{32}',d.name):raise ValueError('bad replay id')
    row=json.loads((d/'summary.json').read_bytes())
    if row['split']!='train' or row['id']!=d.name:raise ValueError('invalid scope')
    prev='0'*64
    with (d/'events.jsonl').open('rb') as f:
        for n,b in enumerate(f):
            ev=json.loads(b)
            if ev['prev']!=prev or n!=ev['n']:raise ValueError('broken training chain')
            if 'packet' in ev:
                if ev['packet']!=f'{n:06}.packet' or (deep and filehash(d/ev['packet'])!=ev['sha256']):raise ValueError('packet changed')
            prev=digest(b)
    if ev['event']!='end' or row['tip']!=prev:raise ValueError('invalid training tip')
    return row

def visible(logpath,cmd):
    """Only one lab call. No host transcript, developer memory or internal reasoning."""
    for b in (logpath/'events.jsonl').open('rb'):
        if b'"event":"command"' in b or b'"event":"return"' in b:
            e=json.loads(b)
            if e['event']=='command' and e['n']==cmd and e['training']:
                yield dict(kind='lab',ns=e['ns'],script=e['script'],revision=e['revision'])
            if e['event']=='return' and e['id']==cmd:
                yield dict(kind='lab_result',ns=e['ns'],**e['shown'])
def publish(logpath):
    if logpath.parent!=EV/'development':raise ValueError('developer training only')
    with (logpath/'events.jsonl').open('rb') as infile:
        rows=[row for row in infile if b'"event":"training_feedback"' in row]
    for b in rows[-1:]:
        e=json.loads(b);s=e['summary'];d=ROOT/'feedback'/s['id']
        if s!=verify_replay(d):raise ValueError('summary mismatch')
        dest=d/'visible.jsonl'
        records=list(visible(logpath,e['command']))
        if len(records)!=2 or records[0]['revision']!=s['revision']:raise ValueError('incomplete call')
        if records[-1]['truncated']:
            records.append(dict(kind='lab_output_continuation',raw=(logpath/f"command-{e['command']}"/'raw.bin').read_bytes().decode('utf-8','replace')[48000:]))
        payload=b''.join(dump(r)+b'\n' for r in records)
        if not dest.exists():newfile(dest,payload)
        if dest.read_bytes()!=payload:raise ValueError('visible record changed')
        return s['id']
def append_tools(d,stream):
    # Called only by the trusted per-rollout TRAINING host on its own CLI log.
    # Select public items from the child's fixed robot tools, never from the test runner.
    names={'observe','execute_actions','measure','run_python','notes'}
    def selected():
        for line in stream:
            q=json.loads(line)
            if q.get('type')!='item.completed':continue
            x=q['item']
            if x['type']=='mcp_tool_call' and x['tool'] in names:
                yield dict(kind='robot_tool',**{k:x.get(k) for k in ('id','tool','arguments','result','status')})
            if x['type']=='agent_message':yield dict(kind='visible_message',text=x['text'])
    if d.parent!=ROOT/'feedback' or verify_replay(d)['split']!='train':raise ValueError()
    newfile(d/'robot-tools.jsonl',b''.join(dump(r)+b'\n' for r in selected()))
