"""Сборка поискового индекса «Полки Чудес» из публичного API Tilda.
Только чтение публичных данных; ключей и персональных данных нет.
Если выгрузка подозрительная — выходит с ошибкой и прежние файлы остаются."""
import json, re, sys, time, os, html, urllib.request

OUT = sys.argv[1] if len(sys.argv) > 1 else 'docs'
ROOT, REC = '848566607491', '5076893701'
API = 'https://store.tildaapi.com/api/getproductslist/?storepartuid=%s&recid=%s&c=%d&size=500&filters%%5Bquantity%%5D=y' % (ROOT, REC, int(time.time()))
HDR = {'Referer': 'https://polkachudes.ru/catalog', 'User-Agent': 'polkachudes-search-index/1.0'}
MIN_TOTAL, MIN_RATIO = 1000, 0.8

def get(url, tries=3):
    for i in range(tries):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=HDR), timeout=60).read())
        except Exception as e:
            if i == tries - 1: raise
            time.sleep(10 * (i + 1))

meta = get(API + '&getparts=true&slice=1&size=1')
products, sl = [], 1
while True:
    d = get(API + '&slice=%d' % sl)
    products += d.get('products') or []
    if not d.get('nextslice'): break
    sl = d['nextslice']
    if sl > 40: sys.exit('слишком много страниц — остановка')

total = int(meta.get('total') or 0)
prev = 0
try: prev = json.load(open(os.path.join(OUT, 'status.json')))['count']
except Exception: pass
n = len(products)
print('товаров:', n, 'API total:', total, 'предыдущая сборка:', prev)
if n < MIN_TOTAL: sys.exit('мало товаров (%d) — файлы не обновлены' % n)
if total and n < total * 0.98: sys.exit('выгрузка неполная (%d из %d)' % (n, total))
if prev and n < prev * MIN_RATIO: sys.exit('товаров меньше %d%% от прошлой сборки — файлы не обновлены' % (MIN_RATIO * 100))

parts = {}
def walk(ps):
    for p in ps or []:
        parts[str(p['uid'])] = p['title']; walk(p.get('subparts'))
walk(meta.get('parts'))
def clean(h):
    return re.sub(r'\s+',' ', re.sub(r'<[^>]+>',' ', html.unescape((h or '').replace('&nbsp;',' ')))).strip()
# 1C-словарь: сервисные значения — состояние товара, не фандом
def dec(v):
    return re.sub(r'\s+',' ', html.unescape(str(v or ''))).strip()
SERVICE={'Оригинальный','Другой фандом','Типы личностей'}
def js(v, d):
    if isinstance(v, str):
        try: return json.loads(v)
        except Exception: return d
    return v or d
dic, D = {}, []
def ix(vals):
    out = []
    for v in vals:
        if not v: continue
        if v not in dic: dic[v] = len(D); D.append(v)
        out.append(dic[v])
    return out
import os as _os
# durable-алиасы из согласованного пакета: карта uid -> [фразы]; дописываются в текстовое поле row[5]
_AL = {}
try:
    _ap = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), 'index-aliases.json')
    _AL = {str(k): [a for a in v if a] for k, v in (json.load(open(_ap, encoding='utf-8')).get('aliases') or {}).items()}
except Exception:
    _AL = {}
core, thumbs = [], []
for p in products:
    ch = js(p.get('characteristics'), [])
    g = js(p.get('gallery'), [])
    img = (g[0].get('img', '') if g else '').replace('https://static.tildacdn.com/', '')
    pu = js(p.get('partuids'), [])
    try: price = round(float(p.get('price') or 0))
    except ValueError: price = 0
    _fand = [dec(c['value']) for c in ch if c.get('title') == 'Фандом' and c.get('value')]
    _svc = [v for v in _fand if v in SERVICE]
    _fand = [v for v in _fand if v not in SERVICE]
    _them = [dec(c['value']) for c in ch if c.get('title') == 'Тематика' and c.get('value')]
    _text = clean(p.get('text'))
    if _svc: _text = (_text + ' ' + ' '.join(v.lower() for v in _svc)).strip()
    _row = [p['uid'], clean(p.get('title', '')),
                 ix(_fand), ix(_them),
                 ix([dec(p.get('brand', ''))]), _text, price, '', '',
                 ix(parts.get(str(u), '') for u in pu)]
    _al = _AL.get(str(p['uid']))
    if _al:
        _row[5] = (' '.join([_row[5]] + _al)).strip()
    core.append(_row)
    thumbs.append([p['uid'], img, (p.get('url') or '').split('/tproduct/')[-1]])
built = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
os.makedirs(OUT, exist_ok=True)
def write(name, obj):
    tmp = os.path.join(OUT, name + '.tmp')
    json.dump(obj, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, os.path.join(OUT, name))
write('core.json', {'v': 1, 'built': built, 'd': D, 'r': core})
write('thumbs.json', thumbs)
write('status.json', {'built': built, 'count': n})
print('готово:', built)

# Home rotation is independent of the search files above. Preserve the prior
# validated snapshot if the Home list is incomplete or changed mid-capture.
def refresh_rotation():
    with open(os.path.join(OUT, 'rotation.json'), encoding='utf-8') as f:
        old = {r[0]: r[1:] for r in json.load(f)['rows']}
    def home(page, size):
        url = ('https://store.tildaapi.com/api/getproductslist/?storepartuid=' + ROOT
               + '&recid=2286771081&filters%5Bquantity%5D=y&size=' + str(size) + '&slice=' + str(page)
               + '&getbreadcrumbs%5B%5D=parts&getbreadcrumbs%5B1%5D=products')
        d = get(url, tries=2)
        if str(d['partuid']) != ROOT or int(d['slice']) != page:
            raise ValueError('unexpected Home route')
        return d
    # Intern native public category trails without changing the ranking rows.
    nodes, paths, refs, node_ids, path_ids = [], [], [], {}, {}
    def public_path(product):
        trail = json.loads(product['breadcrumbs'])
        if not isinstance(trail, list):
            raise ValueError('invalid Home trail')
        path = []
        for i, node in enumerate(trail):
            if (not isinstance(node, dict) or set(node) != {'uid','title','alias','breadcrumbtitle','root'}
                    or type(node['uid']) is not int or not 0 < node['uid'] < 2**53
                    or type(node['root']) is not bool or node['root'] != (i == 0)
                    or not isinstance(node['alias'], str)
                    or not re.fullmatch('/catalog(?:/[A-Za-z0-9_-]+)*', node['alias'])
                    or (node['root'] and (str(node['uid']) != ROOT or node['alias'] != '/catalog'))
                    or any(not isinstance(node[k], str) or re.search(r'[<>\x00-\x1f\x7f]', node[k])
                           for k in ('title','breadcrumbtitle')) or not node['title'].strip()):
                raise ValueError('invalid Home category node')
            pos = node_ids.get(node['uid'])
            if pos is None:
                pos = node_ids[node['uid']] = len(nodes)
                nodes.append(node)
            if nodes[pos] != node or pos in path:
                raise ValueError('inconsistent Home category path')
            path.append(pos)
        key = tuple(path)
        if key not in path_ids:
            path_ids[key] = len(paths)
            paths.append(path)
        return path_ids[key]
    total, rows, seen = None, [], set()
    for page in range(1, 41):
        batch = home(page,500)
        if total is None:
            total = int(batch['total'])
        if total != int(batch['total']):
            raise ValueError('Home total changed')
        for p in batch['products']:
            uid = str(p['uid'])
            if uid in seen or not re.fullmatch('[1-9][0-9]{0,17}',uid):
                raise ValueError('bad Home uid')
            seen.add(uid)
            # No inferred credits or availability for unreviewed products.
            artists, approved, age = old.get(uid, [[],0,0])
            movable = int(bool(approved and artists and re.fullmatch('[1-9][0-9]*',str(p.get('quantity')))))
            refs.append(public_path(p))
            rows.append([uid,artists,movable,age])
        if not batch.get('nextslice'):
            break
        if int(batch['nextslice']) != page+1 or page == 40:
            raise ValueError('bad pagination')
    if len(rows)!=total or total<max(MIN_TOTAL, MIN_RATIO*len(old)):
        raise ValueError('incomplete Home list')
    first = home(1,24)
    prefix = [x[0] for x in rows[:24]]
    if (prefix[:2]!=['617140928983','123363072933'] or int(first['total'])!=total
            or prefix!=[str(p['uid']) for p in first['products']]
            or refs[:24]!=[public_path(p) for p in first['products']]):
        raise ValueError('Home pins or page changed')
    write('rotation.json', {'captured':int(time.time()), 'rows':rows,
                            'crumbs':{'nodes':nodes,'paths':paths,'refs':refs}})
    print('Home rotation:',total)
try:
    refresh_rotation()
except Exception as exc:
    print('::warning::Home rotation retained previous snapshot: '+type(exc).__name__)
