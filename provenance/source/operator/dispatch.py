"""Frozen-only atomic dispatch journal. A GPU slot is leased separately by the actual host."""
from pathlib import Path
import sqlite3,json,time,hashlib,re,contextlib,os
class Journal:
    def __init__(self,path,freeze,tasks):
        if not re.fullmatch('[a-f0-9]{64}',freeze) or len(tasks)!=16 or len(set(tasks))!=16:raise ValueError('invalid binding')
        self.db=sqlite3.connect(path,timeout=30,isolation_level=None)
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS run(id INTEGER PRIMARY KEY CHECK(id=1),freeze TEXT NOT NULL,plan TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS episodes(task TEXT,idx INTEGER,seq INTEGER UNIQUE,dispatch INTEGER,gpu INTEGER,start_ns INTEGER,ended_ns INTEGER,outcome TEXT,receipt TEXT, PRIMARY KEY(task,idx))')
        self.db.execute('CREATE UNIQUE INDEX IF NOT EXISTS live ON episodes(gpu) WHERE dispatch=1 AND ended_ns IS NULL')
        self.freeze=freeze
        plan=json.dumps(list(tasks))
        with self.tx():
            if not self.db.execute('select count(*) from run').fetchone()[0]:
                self.db.execute('insert into run values(1,?,?)',(freeze,plan))
                self.db.executemany('insert into episodes(task,idx,seq,dispatch) values(?,?,?,0)',[(t,i,16*i+j) for i in range(50) for j,t in enumerate(tasks)])
            if self.db.execute('select freeze,plan from run').fetchone()!=(freeze,plan):raise ValueError('different frozen run')
            if set(self.db.execute('select task,idx from episodes'))!={(t,i) for i in range(50) for t in tasks}:raise ValueError('plan changed')
    @contextlib.contextmanager
    def tx(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:yield
        except BaseException:self.db.rollback();raise
        else:self.db.commit()
    def claim(self,gpu,current_hash):
        if type(gpu)!=int or gpu not in range(8) or self.freeze!=current_hash:raise ValueError('invalid GPU or freeze')
        with self.tx():
            pair=self.db.execute('select task,idx from episodes where dispatch=0 order by seq limit 1').fetchone()
            if pair:self.db.execute('update episodes set dispatch=1,gpu=?,start_ns=? where task=? and idx=? and dispatch=0',(gpu,time.time_ns(),*pair))
            return pair
    def finish(self,pair,status,receipt_hash,current_hash):
        if status not in ('success','failure','timeout','error','interrupted') or current_hash!=self.freeze or not re.fullmatch('[0-9a-f]{64}',receipt_hash):raise ValueError('invalid result')
        with self.tx():
            if self.db.execute('update episodes set ended_ns=?,outcome=?,receipt=? where task=? and idx=? and dispatch=1 and ended_ns is null',(time.time_ns(),status,receipt_hash,*pair)).rowcount!=1:raise ValueError('unclaimed or duplicate')
    def pending(self):
        return self.db.execute('select task,idx,gpu from episodes where dispatch=1 and ended_ns is null').fetchall()
    def close(self):self.db.close()
