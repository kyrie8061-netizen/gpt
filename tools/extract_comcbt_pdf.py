#!/usr/bin/env python3
"""2단 레이아웃 기출문제 PDF를 문제 JSON으로 변환한다.

사용법: python3 tools/extract_comcbt_pdf.py <pdf>... --out data
필요: poppler-utils (pdftohtml)

출력: <out>/<시험일>.json, <out>/images/<시험일>/*.png|jpg
- 채워진 번호(❶❷❸❹)를 정답으로 읽는다.
- 그림은 위치로 문제 본문/보기에 연결한다.
- 사람이 확인해야 할 문항은 questions[].issues 에 적는다.
"""
import argparse, json, os, re, shutil, subprocess, tempfile
import xml.etree.ElementTree as ET

MARKS = {'①': 1, '②': 2, '③': 3, '④': 4}
FILLED = {'❶': 1, '❷': 2, '❸': 3, '❹': 4}
ALL_MARKS = {**MARKS, **FILLED}
MARK_RE = re.compile('[①②③④❶❷❸❹]')
SUP = str.maketrans('0123456789+-', '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻')
SUB = str.maketrans('0123456789+-', '₀₁₂₃₄₅₆₇₈₉₊₋')
SUBJ_RE = re.compile(r'^\s*(\d)\s*과목\s*:\s*(.+?)\s*$')
Q_RE = re.compile(r'^\s*(\d{1,2})\.\s+')
BOILER_RE = re.compile(r'(최강\s*자격증\s*기출문제\s*)?전자문제집\s*CBT\s*(홈페이지)?\s*:?\s*www\.comcbt\.com\S*')
STOP_RE = re.compile(r'오답\s*및\s*오탈자|www\.comcbt\.com/xe|\[다운로드\]')


def small(text, kind):
    t = text.strip()
    if t and all(c in '0123456789+-' for c in t):
        return t.translate(SUP if kind == 'sup' else SUB)
    return ('^(%s)' if kind == 'sup' else '_(%s)') % t


def load(pdf, work):
    """PDF를 읽기 순서대로 된 줄/그림 목록으로 바꾼다."""
    base = os.path.join(work, 'p')
    subprocess.run(['pdftohtml', '-xml', '-q', pdf, base], check=True, stdout=subprocess.DEVNULL)
    raw = open(base + '.xml', 'rb').read().decode('utf-8', 'replace')
    raw = re.sub(r'family="[^"]*"', 'family=""', raw)  # 깨진 글꼴 이름 제거
    root = ET.fromstring(raw.encode('utf-8'))
    sizes = {f.get('id'): int(f.get('size')) for f in root.iter('fontspec')}
    title, items = '', []
    for page in root.iter('page'):
        pno = int(page.get('number'))
        W, H = int(page.get('width')), int(page.get('height'))
        frags = []
        for el in page:
            top, left = int(el.get('top', 0)), int(el.get('left', 0))
            in_margin = top < 0.06 * H or top > 0.96 * H
            if el.tag == 'image':
                if in_margin:
                    continue
                w, h = int(el.get('width')), int(el.get('height'))
                items.append({'kind': 'img', 'page': pno, 'col': 0 if left + w / 2 < W / 2 else 1,
                              'top': top, 'bottom': top + h, 'left': left,
                              'src': os.path.join(work, os.path.basename(el.get('src')))})
            elif el.tag == 'text':
                txt = ''.join(el.itertext())
                if top < 0.06 * H:
                    title += txt
                    continue
                if in_margin:
                    continue
                frags.append({'top': top, 'left': left, 'w': int(el.get('width')),
                              'size': sizes.get(el.get('font'), 13), 'txt': txt,
                              'col': 0 if left < W / 2 - 5 else 1})
        for col in (0, 1):
            cf = [f for f in frags if f['col'] == col]
            if not cf:
                continue
            body = max(set(f['size'] for f in cf), key=lambda s: sum(f['size'] == s for f in cf))
            lines = []
            for f in sorted((f for f in cf if f['size'] > body - 3), key=lambda f: (f['top'], f['left'])):
                ln = next((l for l in lines if abs(l['top'] - f['top']) <= 3), None)
                if ln:
                    ln['frags'].append(f)
                else:
                    lines.append({'top': f['top'], 'frags': [f]})
            for f in (f for f in cf if f['size'] <= body - 3):  # 위/아래 첨자
                best = min(lines, key=lambda l: abs(l['top'] - f['top']), default=None)
                if best is None or abs(best['top'] - f['top']) > 9:
                    lines.append({'top': f['top'], 'frags': [f]})
                else:
                    best['frags'].append(dict(f, txt=small(f['txt'], 'sup' if f['top'] < best['top'] else 'sub')))
            for ln in lines:
                text, xs, prev_end = '', [], None
                for f in sorted(ln['frags'], key=lambda f: f['left']):
                    if prev_end is not None and f['left'] - prev_end > 12:
                        text += '   '  # 떨어진 조각 사이는 넓은 공백
                        xs += [prev_end] * 3
                    n = max(len(f['txt']), 1)
                    text += f['txt']
                    xs += [f['left'] + f['w'] * i / n for i in range(len(f['txt']))]
                    prev_end = f['left'] + f['w']
                items.append({'kind': 'line', 'page': pno, 'col': col, 'top': ln['top'],
                              'text': text, 'xs': xs})
    items.sort(key=lambda it: (it['page'], it['col'], it['top']))
    return title, items


def candidates(text):
    """줄 안의 번호 기호 후보. strict=True 는 보기 번호일 가능성이 높은 것
    (정답 표시이거나, 줄 맨 앞, 넓은 공백 뒤). '( ① )'처럼 괄호 안은 보기 번호가 아니다."""
    res = []
    for m in MARK_RE.finditer(text):
        before, after = text[:m.start()], text[m.end():]
        if before.rstrip().endswith('(') or after.lstrip().startswith(')'):
            continue
        strict = m.group() in FILLED or not before.strip() or before.endswith('   ')
        res.append((m.start(), ALL_MARKS[m.group()], m.group() in FILLED, strict))
    return res


def split_question(q):
    """문제에 속한 줄들을 본문과 보기 1~4로 나눈다.
    보기 번호는 1→2→3→4 순서로 고르되, 같은 번호 후보가 여럿이면 strict 후보를 우선한다.
    (보기 안의 '① 적자색, ② 540' 같은 기호는 건너뛴다.)"""
    cands = []  # (line_idx, pos, n, filled, strict)
    for li, ln in enumerate(q['_lines']):
        cands += [(li,) + c for c in candidates(ln['text'])]
    chosen, start = [], 0
    for k in (1, 2, 3, 4):
        rest = [c for c in cands[start:] if c[2] == k]
        if not rest:
            break
        nxt = [c for c in cands[start:] if c[2] == k + 1 and c[4]]
        limit = cands.index(nxt[0]) if nxt else len(cands)
        strict = [c for c in rest if c[4] and cands.index(c) < limit]
        pick = strict[0] if strict else rest[0]
        chosen.append(pick)
        start = cands.index(pick) + 1
    # 본문/보기 텍스트 만들기
    q['stem'], q['options'] = '', []
    for li, ln in enumerate(q['_lines']):
        text, pos = ln['text'], 0
        line_cuts = sorted(c for c in chosen if c[0] == li)
        segs = []
        for c in line_cuts:
            segs.append((None, text[pos:c[1]]))
            pos = c[1] + 1
            segs.append((c, None))
        segs.append((None, text[pos:]))
        for c, t in segs:
            if c is not None:
                xs = ln['xs']
                q['options'].append({'n': c[2], 'text': '', 'correct': c[3], 'images': [],
                                     '_pos': (ln['page'], ln['col'], ln['top'], xs[c[1]] if c[1] < len(xs) else 0)})
            elif t.strip():
                # 줄 끝 공백이 있으면 단어 경계, 없으면 줄바꿈으로 잘린 단어라서 그대로 붙인다
                if q['options']:
                    q['options'][-1]['text'] += t.lstrip()
                else:
                    q['stem'] += t.lstrip()


def parse(items):
    questions, subject, q, expected = [], None, None, 1
    for it in items:
        if it['kind'] == 'img':
            if q is not None:
                q['_imgs'].append(it)
            continue
        line = it['text']
        if STOP_RE.search(line):
            if expected > 60:
                break
            continue
        m = SUBJ_RE.match(line)
        if m and not MARK_RE.search(line):
            subject = {'no': int(m.group(1)), 'name': re.sub(r'\s+', ' ', m.group(2))}
            continue
        m = Q_RE.match(line)
        if m and int(m.group(1)) == expected and not MARK_RE.search(line[:m.end()]):
            q = {'no': expected, 'subject': subject, '_lines': [], '_imgs': []}
            questions.append(q)
            expected += 1
            it = dict(it, text=line[m.end():], xs=it['xs'][m.end():])
        if q is None:
            continue
        t = BOILER_RE.sub('', it['text'])
        if t != it['text']:
            it = dict(it, text=t, xs=it['xs'][:len(t)])
        q['_lines'].append(it)
    for q in questions:
        split_question(q)
        q['images'] = []
        first_opt = q['options'][0]['_pos'] if q['options'] else None
        for img in q.pop('_imgs'):
            # 보기 줄이 그림 높이 안에 들어 있으면 그 보기의 그림
            same_row = [o for o in q['options'] if o['_pos'][:2] == (img['page'], img['col'])
                        and img['top'] - 8 <= o['_pos'][2] and o['_pos'][2] + 6 <= img['bottom']
                        and o['_pos'][3] <= img['left'] + 8]
            if same_row:
                max(same_row, key=lambda o: o['_pos'][3])['images'].append(img['src'])
            elif first_opt is None or (img['page'], img['col'], img['top']) < first_opt[:3]:
                q['images'].append(img['src'])
            else:
                above = [o for o in q['options'] if o['_pos'][:3] <= (img['page'], img['col'], img['top'])]
                (above[-1] if above else q['options'][-1])['images'].append(img['src'])
        q.pop('_lines')
        for o in q['options']:
            o.pop('_pos')
    return questions


UNFILL = str.maketrans('❶❷❸❹', '①②③④')


def clean(s):
    # 본문/보기 안의 채워진 기호는 PDF 제작 시 정답 강조가 잘못 번진 것이므로 일반 기호로 되돌린다
    return re.sub(r'\s+', ' ', s.replace('\xa0', ' ')).strip().translate(UNFILL)


def convert(pdf, outdir):
    work = tempfile.mkdtemp()
    try:
        title, items = load(pdf, work)
        qs = parse(items)
        m = re.search(r'(\d{4})\s*년\s*(\d{2})\s*월\s*(\d{2})\s*일', title)
        date = '-'.join(m.groups()) if m else os.path.splitext(os.path.basename(pdf))[0]
        img_dir = os.path.join(outdir, 'images', date)
        os.makedirs(img_dir, exist_ok=True)
        problems = []
        for q in qs:
            def keep(srcs, tag):
                out = []
                for k, src in enumerate(srcs, 1):
                    name = f'q{q["no"]:02d}{tag}-{k}{os.path.splitext(src)[1]}'
                    shutil.copy(src, os.path.join(img_dir, name))
                    out.append(f'images/{date}/{name}')
                return out
            q['stem'] = clean(q['stem'])
            q['images'] = keep(q['images'], '')
            for o in q['options']:
                o['text'] = clean(o['text'])
                o['images'] = keep(o['images'], f'-o{o["n"]}')
            q['answer'] = [o['n'] for o in q['options'] if o.pop('correct')]
            note = re.search(r'\(([^()]*(?:출제되지 않는|기존\s*정답|개정)[^()]*)\)', q['stem'])
            q['note'] = note.group(1) if note else None
            issues = []
            if [o['n'] for o in q['options']] != [1, 2, 3, 4]:
                issues.append('보기 번호 이상: %s' % [o['n'] for o in q['options']])
            if len(q['answer']) != 1:
                issues.append(f'정답 표시 {len(q["answer"])}개')
            if any(not o['text'] and not o['images'] for o in q['options']):
                issues.append('빈 보기')
            if re.search(r'<보기>|그림|다음\s*(표[는를에의]|그래프)', q['stem']) and not q['images']:
                issues.append('보기/그림 언급, 이미지 없음')
            q['issues'] = issues
            problems += [(q['no'], i) for i in issues]
        if len(qs) != 60:
            problems.append((0, f'문항 수 {len(qs)}개 (60개 예상)'))
        exam = {'exam': '환경기능사 필기', 'date': date,
                'source': 'www.comcbt.com 전자문제집 CBT PDF (사용자 제공)',
                'source_file': os.path.basename(pdf), 'count': len(qs), 'questions': qs}
        with open(os.path.join(outdir, f'{date}.json'), 'w', encoding='utf-8') as f:
            json.dump(exam, f, ensure_ascii=False, indent=1)
        return date, len(qs), problems
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('pdfs', nargs='+')
    ap.add_argument('--out', default='data')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    for p in sorted(a.pdfs):
        date, n, probs = convert(p, a.out)
        print(f'{date}: {n}문항, 확인 필요 {len(probs)}건')
        for no, msg in probs:
            print(f'   {no:>2}번: {msg}')
