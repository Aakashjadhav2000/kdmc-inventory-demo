"""Export immutable V0.3 workbook rows into reviewable text; no spreadsheet edits."""
import csv
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from collections import Counter
import re
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'docs/baseline/requirements-tracker-v0.3.xlsx'
OUT = ROOT / 'docs/traceability'
NS = {'x':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
def read_rows(z, i):
    strings = [''.join(t.text or '' for t in item.findall('.//x:t',NS)) for item in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('x:si',NS)]
    rows=[]
    for row in ET.fromstring(z.read(f'xl/worksheets/sheet{i}.xml')).findall('.//x:row',NS):
        cells={}
        for cell in row.findall('x:c',NS):
            letters=re.match(r'[A-Z]+',cell.attrib['r']).group()
            idx=0
            for c in letters: idx=idx*26+ord(c)-64
            val=cell.findtext('x:v',default='',namespaces=NS)
            if cell.get('t')=='s': val=strings[int(val)]
            if cell.get('t')=='inlineStr': val=''.join(t.text or '' for t in cell.findall('.//x:t',NS))
            cells[idx]=val
        rows.append(cells)
    width=max(rows[0]); return [[r.get(j,'') for j in range(1,width+1)] for r in rows if any(r.values())]
def main():
    OUT.mkdir(exist_ok=True)
    with ZipFile(SRC) as z:
        tables={name:read_rows(z,i) for i,name in [(2,'requirements'),(3,'tests'),(4,'decisions')]}
    for name,rows in tables.items():
        with (OUT/f'{name}.csv').open('w',encoding='utf-8',newline='') as f: csv.writer(f).writerows(rows)
    req,tests,dec=(tables[n][1:] for n in ('requirements','tests','decisions'))
    assert len(req)==149 and len(tests)==164 and len(dec)==16
    assert len({r[0] for r in req})==149 and len({r[0] for r in tests})==164
    assert {r[1] for r in tests} <= {r[0] for r in req}
    assert {r[0] for r in req} <= {r[1] for r in tests}
    print('Requirements:',Counter(r[1] for r in req)); print('Tests:',Counter(r[2] for r in tests)); print('Decisions:',len(dec))
if __name__=='__main__': main()
