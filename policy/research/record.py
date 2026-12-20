"""Development only. Build a full chronological public training ledger and counts."""
import csv
import sys
import json
from collections import Counter
from pathlib import Path
import trainlab


def runs():
    tasks = sorted(p.stem.removeprefix('record_dataset_') for p in Path('/h5').glob('record_dataset_*.h5'))
    assert len(tasks)==16
    rows = sorted((r for task in tasks for r in trainlab.runs(task)),key=lambda r:r['start_ns'])
    return rows


def main():
    keys = 'id revision task seed start_ns end_ns steps disposition success terminated truncated error_message failure_reason goal'.split()
    writer = csv.DictWriter(sys.stdout, fieldnames=keys, extrasaction='ignore')
    writer.writeheader()
    counts = Counter()
    for row in runs():
        writer.writerow(row)
        rev = row['revision'][:10]
        counts[rev,row.get('success')]+=1
        errors=[]
        for call in trainlab.robot_tools(row['id']):
            if call.get('kind')!='robot_tool':
                continue
            result = call['result']['content'][0].get('text','')
            try:
                d = json.loads(result)
                if d.get('error'):
                    errors.append(str(d['error'])[:100])
            except ValueError:
                errors.append(result[:100])
        print(rev,row['task'],row.get('success'),row['steps'],row.get('failure_reason'),errors,file=sys.stderr)
    print(counts,file=sys.stderr)


if __name__=='__main__':
    main()
