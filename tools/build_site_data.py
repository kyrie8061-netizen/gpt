#!/usr/bin/env python3
"""data/*.json (추출 결과)를 사이트용 site/questions.json 과 site/images/ 로 묶는다.
questions.json 은 한 줄에 문항 하나인 JSON 배열이다."""
import glob, json, os, shutil, sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src, dst = os.path.join(root, 'data'), os.path.join(root, 'site')
SUBJECTS = {1: '대기오염방지', 2: '폐수처리', 3: '폐기물처리', 4: '소음진동'}
rows = []
for f in sorted(glob.glob(os.path.join(src, '2*.json'))):
    j = json.load(open(f, encoding='utf-8'))
    for q in j['questions']:
        rows.append({
            'id': f"{j['date']}-{q['no']:02d}", 'd': j['date'], 'n': q['no'],
            's': q['subject']['no'], 'q': q['stem'], 'qi': q['images'],
            'o': [{'t': o['text'], 'i': o['images']} for o in q['options']],
            'a': q['answer'][0], 'note': q['note']})
shutil.rmtree(os.path.join(dst, 'images'), ignore_errors=True)
shutil.copytree(os.path.join(src, 'images'), os.path.join(dst, 'images'))
with open(os.path.join(dst, 'questions.json'), 'w', encoding='utf-8') as out:
    out.write('[\n' + ',\n'.join(json.dumps(r, ensure_ascii=False, separators=(',', ':')) for r in rows) + '\n]\n')
print(len(rows), 'questions,', os.path.getsize(os.path.join(dst, 'questions.json')), 'bytes')
