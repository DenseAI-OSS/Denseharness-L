"""Rebuild selection tables from the public train ledger, offline only."""
import csv
from collections import Counter
from pathlib import Path
from research.record import runs

V = {'1f30c26df6':1,'54a98c0bd7':2,'482fa85446':3,'8f49e63c4c':3,
     '4ef10375b0':4,'03211281e6':5,'e69a28575d':6,'de69cc4d96':7,'01dbd6caa5':8}
# Manually transcribed final status() counts in alphabetical task order.
USED = (4,4,8,4,10,8,4,4,6,4,7,6,5,4,4,4)
RISKS = [
'多轮入箱和最后按钮成功。物体补充、遮挡下重复计数仍须防范',
'限时按压和顺序揭盖成功。早期暂态颜色可能漏检',
'持续运动场景的跟随抓取成功。拥挤时遮挡和身份交叉仍有风险',
'同端同侧插入成功。小孔误差、夹持滑移影响大',
'长钩及击球均成功。接近关节极端仍可能突变，一种方法重置中断，已无余量',
'倾斜笔杆长序列成功。高初始位姿、可见圆柱和拟合误差影响补偿',
'高亮定位、逐个抓取和结束成功。短闪与手遮挡可能重叠',
'重复摆放及结束成功。物体挪动后须重新定位并核对次数',
'短笔绕柱成功。柱体受碰撞、连续转腕和弧线宽度仍有风险',
'按指定次序过点后停止成功。周期改变和按压延迟影响时机',
'移动目标多次往返成功。目标再次移动可能导致少计或错序',
'按压后落点回忆成功。相同环交换、合并时难以区分',
'指定次序落点成功。视频抽样、重复放置和遮挡可能混淆',
'识别及重复取放成功。非方形抓持和遮挡仍有风险',
'按视频顺序揭盖成功。多物体分组及遮挡前身份需核对',
'交换后顺序揭盖成功。同形容器近距离交叉仍可能跟丢']


def main():
    rows = runs()
    assert len({r['id'] for r in rows})==len(rows)==86
    assert all(r['split']=='train' for r in rows)
    tasks=sorted({r['task'] for r in rows})
    assert tuple(Counter(r['task'] for r in rows)[t] for t in tasks)==USED
    with Path('research/attempts.csv').open() as f:
        saved=list(csv.DictReader(f))
    assert len(saved)==len(rows)
    for a,b in zip(rows,saved):
        assert all(str(a.get(k))==val or (a.get(k) is None and not val) for k,val in b.items())
    ver=lambda r:V[r['revision'][:10]]
    ok=lambda items:sum(r.get('success') is True for r in items)
    print('# Hybrid 训练明细\n')
    print('|策略|真实启动|公开成功|未完成记录|不同任务|控制步|\n|---|---:|---:|---:|---:|---:|')
    for i in range(1,9):
        g=[r for r in rows if ver(r)==i]
        print(f"|V{i}|{len(g)}|{ok(g)}|{sum(r['disposition']=='incomplete' for r in g)}|{len(set(r['task'] for r in g))}|{sum(r['steps'] for r in g)}|")
    print('\n每项取预定对照场景。V6 额外跑一次 RouteStick，V8 额外跑一次 MoveCube，均成功。全程分数含所有历史版本和中断。V8 的步数与场景列对齐。\n')
    print('|任务|全程成功/启动|余量|对照种子|V6|V8|V8 步|V8 证据及未决风险|\n|---|---:|---:|---:|---|---|---:|---|')
    pair=[]
    for task,risk in zip(tasks,RISKS,strict=True):
        g=[r for r in rows if r['task']==task]
        a=[r for r in g if ver(r)==6 and (task!='RouteStick' or r['seed']==1822726029)]
        b=[r for r in g if ver(r)==8 and (task!='MoveCube' or r['seed']==2026522092)]
        assert len(a)==len(b)==1 and a[0]['seed']==b[0]['seed']
        pair.append((ok(a),ok(b)))
        assert ok(b)==1 and b[0]['terminal']
        print(f"|{task}|{ok(g)}/{len(g)}|{10-len(g)}|{b[0]['seed']}|{ok(a)}|{ok(b)}|{b[0]['steps']}|{risk}|")
    assert tuple(map(sum,zip(*pair)))==(15,16)
    print('\n## 第八版全部启动\n')
    print('|任务|种子|回放 ID|步|总秒数含初始化|\n|---|---:|---|---:|---:|')
    for r in rows:
        if ver(r)!=8:continue
        assert r['success'] is True and r['terminal'] and r['terminated']
        print(f"|{r['task']}|{r['seed']}|{r['id']}|{r['steps']}|{(r['end_ns']-r['start_ns'])/1e9:.1f}|")
    print('\n## 所有未成功的启动\n')
    print('|版本|任务|回放 ID|步|处置|公开原因原文或缺失标记|\n|---|---|---|---:|---|---|')
    for r in rows:
        if r.get('success') is True:continue
        print(f"|V{ver(r)}|{r['task']}|{r['id']}|{r['steps']}|{r['disposition']}|{r.get('failure_reason') or '未提供'}|")


if __name__=='__main__':
    main()
