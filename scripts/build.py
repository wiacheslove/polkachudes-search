"""Сборка поискового индекса «Полки Чудес» из публичного API Tilda.
Только чтение публичных данных; ключей и персональных данных нет.
Если выгрузка подозрительная — выходит с ошибкой и прежние файлы остаются."""
import json, re, sys, time, os, html, urllib.request, tempfile, fcntl
from decimal import Decimal
from pathlib import Path

OUT = sys.argv[1] if len(sys.argv) > 1 else 'docs'
ROOT, REC = '848566607491', '5076893701'
CAPTURE = int(time.time())  # Start of this actual source read, not the time of publication.
BASE = 'https://store.tildaapi.com/api/getproductslist/'
HDR = {'Referer': 'https://polkachudes.ru/catalog', 'User-Agent': 'polkachudes-search-index/1.0'}
MIN_TOTAL, MIN_RATIO = 1000, 0.8

def check(ok, message):
    if not ok:
        raise ValueError(message)

def number(value):
    check(type(value) in (int, str) and re.fullmatch('0|[1-9][0-9]*', str(value)), 'invalid source count/slice')
    return int(value)

def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HDR), timeout=40) as response:
                check(response.status == 200 and response.geturl() == url, 'unexpected public source')
                return json.load(response)
        except (OSError, ValueError) as exc:
            if i == tries - 1:
                raise RuntimeError('public source read failed: '+type(exc).__name__) from None
            time.sleep(5 * (i + 1))

def capture(rec, home=False):
    """Strict per-page count, complete cursor chain and UID uniqueness (E capture contract)."""
    def fetch(page, size, expected=None):
        flags = '&getbreadcrumbs%5B%5D=parts&getbreadcrumbs%5B1%5D=products' if home else ('&getparts=true' if page == 1 else '')
        url = f'{BASE}?storepartuid={ROOT}&recid={rec}&c={CAPTURE}&size={size}&slice={page}&filters%5Bquantity%5D=y{flags}'
        data = get(url)
        check(str(data['partuid']) == ROOT and number(data['slice']) == page, 'wrong route or page')
        total = number(data['total'])
        check(expected is None or expected == total, 'source total changed')
        batch = data['products']; remaining = total - (page-1)*size
        check(remaining>0 and isinstance(batch,list) and len(batch)==min(remaining,size), 'incomplete page')
        cursor = data.get('nextslice')
        check(number(cursor)==page+1 if remaining>size else cursor in (None,False,0,'0',''), 'partial or invalid cursor')
        return data,total
    total=None; result=[]; seen=set(); parts=None
    for page in range(1,41):
        data,total = fetch(page,500,total)
        if page == 1 and not home:
            parts=data['parts'];check(isinstance(parts,list) and parts,'missing native categories')
        for product in data['products']:
            uid = str(product['uid'])
            check(re.fullmatch('[1-9][0-9]{0,17}',uid) and int(uid)<2**53 and uid not in seen, 'invalid or duplicate parent')
            check(isinstance(product.get('title'),str) and product['title'].strip(),'missing product title')
            seen.add(uid);result.append(product)
        if len(result) == total: break
    check(len(result)==total==len(seen), 'incomplete public assortment')
    # Independent small read catches count, ordering and field changes at the source boundary.
    first,_ = fetch(1,24,total)
    fields = ('uid','title','text','brand','price','quantity','partuids','characteristics','gallery','url','breadcrumbs')
    check(all([a.get(k) for k in fields]==[b.get(k) for k in fields]
              for a,b in zip(result[:24],first['products'])), 'native prefix changed during capture')
    return result,parts

def public_price(value):
    # Missing or malformed is not free. Preserve native fractional prices if present.
    check(type(value) in (str,int,float) and re.fullmatch(r'(?:0|[1-9][0-9]{0,11})(?:[.][0-9]{1,4})?', str(value)), 'invalid native price')
    price=Decimal(str(value))
    return int(price) if price==int(price) else float(price)

# All four files are published by a single Git commit. Fail before changing any
# output on source/validation errors. Worktrees shared by local runs have one lock.
out=Path(OUT)
def build():
    with (out/'status.json').open(encoding='utf-8') as f: prev=number(json.load(f)['count'])
    products,categories=capture(REC);meta={'parts':categories};n=len(products)
    check(n>=max(MIN_TOTAL,MIN_RATIO*prev),'suspicious search contraction: retained previous generation')
    print('search source:',n,'previous:',prev)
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
        if v is None or v == '': return d
        if isinstance(v, str): v=json.loads(v)
        if v is None: return d
        check(isinstance(v,list),'invalid public list; previous generation retained')
        return v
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
    _ap = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), 'index-aliases.json')
    with open(_ap, encoding='utf-8') as f:
        _AL = {str(k):[a for a in v if a] for k,v in json.load(f)['aliases'].items()}
    core, thumbs = [], []
    for p in products:
        ch = js(p.get('characteristics'), [])
        g = js(p.get('gallery'), [])
        img = (g[0].get('img', '') if g else '').replace('https://static.tildacdn.com/', '')
        pu = js(p.get('partuids'), [])
        price = public_price(p.get('price'))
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
    built=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(CAPTURE))
    pending={}
    def write(name,obj):
        pending[name]=json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    write('core.json', {'v': 1, 'built': built, 'd': D, 'r': core})
    write('thumbs.json', thumbs)
    write('status.json', {'built': built, 'count': n})

    # Search and Home are independent sources, promoted only as one complete generation.
    def refresh_rotation():
        with open(os.path.join(OUT, 'rotation.json'), encoding='utf-8') as f:
            prior_rows=json.load(f)['rows']
        old={}
        for row in prior_rows:
            check(type(row) is list and len(row)==4,'invalid prior Home row')
            uid,artists,approved,age=row
            check(type(uid) is str and uid.isascii() and uid.isdigit() and uid not in old
                  and type(artists) is list and all(type(i) is int and 0<i<2**53 for i in artists)
                  and len(set(artists))==len(artists) and type(approved) is int and approved in (0,1)
                  and type(age) is int and age in (0,1,2),'invalid prior Home credit')
            old[uid]=[artists,approved,age]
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
        captured_rows,_=capture('2286771081',home=True)
        total, rows=len(captured_rows),[]
        check(total>=max(MIN_TOTAL,MIN_RATIO*len(old)),'suspicious Home contraction: retained previous generation')
        for p in captured_rows:
            uid=str(p['uid']); artists,approved,age=old.get(uid,[[],0,0])
            movable=int(bool(approved and artists and re.fullmatch('[1-9][0-9]*',str(p.get('quantity')))))
            refs.append(public_path(p));rows.append([uid,artists,movable,age])
        check([r[0] for r in rows[:2]]==['617140928983','123363072933'],'pinned order changed: review native V1 contract')
        snapshot={'captured':CAPTURE,'rows':rows,'crumbs':{'nodes':nodes,'paths':paths,'refs':refs}}
        write('rotation.json',snapshot)
        check(len(pending['rotation.json'])<=550000 and len(rows)<=16000 and len(nodes)<=2000 and len(paths)<=3000 and
              all(len(path)<=30 for path in paths) and all(len(node[k].encode('utf-16-le'))//2<=512 for node in nodes
              for k in ('title','breadcrumbtitle')), 'V1 capacity exceeded; never truncate')
        print('Home rotation:',total)
    refresh_rotation()
    # Never publish a partial version: all fetches, validation and serialisation
    # complete before any live path is replaced. Canonical publication is the
    # workflow's single non-forced, fast-forward Git commit of all four files.
    with tempfile.TemporaryDirectory(dir=out,prefix='.stage-') as tmp:
        for name, content in pending.items():
            Path(tmp,name).write_bytes(content)
        for name in pending: os.replace(Path(tmp,name),out/name)
    print('validated generation:',built,'search:',len(core))
if __name__=='__main__':
    fd=os.open(out,os.O_RDONLY)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        build()
    finally: os.close(fd)
