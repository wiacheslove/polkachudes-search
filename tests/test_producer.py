"""Changed-risk tests for the existing search and V1 producer, no external requests."""
import contextlib, hashlib, io, json, runpy, sys, tempfile, unittest, urllib.parse
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/build.py'
ROOT, SEARCH, HOME = '848566607491', '5076893701', '2286771081'
IDS = [617140928983, 123363072933] + list(range(100000000003, 100000001003))
PROTECTED = ('core.json','thumbs.json','status.json','rotation.json')
def body(rows, ids):
    return {'captured':1798180000,'rows':[[str(u), [12],1,0] for u in ids],
            'crumbs':{'nodes':[],'paths':[[]],'refs':[0]*len(rows)}}
def make_products():
    return [{'uid':u,'title':'Позиция '+str(u),'price':'50.0000','quantity':'2','gallery':'[]','breadcrumbs':'[]','partuids':'[]','characteristics':[]} for u in IDS]
class Reply(io.BytesIO):
    status=200
    def geturl(self): return self.url
def source(rows, fault=None):
    def open_(req, **kw):
        q=urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)
        rec=q['recid'][0];page=int(q['slice'][-1]);size=int(q['size'][-1])
        assert rec in (SEARCH, HOME) and q['filters[quantity]']==['y']
        seg=[p.copy() for p in rows[(page-1)*size:page*size]]
        data={'partuid':int(ROOT),'slice':page,'total':len(rows),'products':seg,'parts':[{'uid':int(ROOT),'title':'Каталог'}],
              'nextslice':page+1 if page*size<len(rows) else False}
        if fault: fault(rec, page, size, data)
        a=Reply(json.dumps(data).encode());a.url=req.full_url;return a
    return open_
class Producer(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.out=Path(self.tmp.name)
        self.rows=make_products()
        initial={'core.json':{'v':1,'d':[],'r':[]},'thumbs.json':[],'status.json':{'built':'prior','count':len(self.rows)},'rotation.json':body(self.rows,IDS)}
        for n,b in initial.items(): (self.out/n).write_text(json.dumps(b))
    def vals(self): return {n:(self.out/n).read_bytes() for n in PROTECTED}
    def build(self,f=None):
        with patch.object(sys,'argv',[str(SCRIPT),str(self.out)]), patch('urllib.request.urlopen',source(self.rows,f)), patch('time.sleep'), contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(SCRIPT),run_name='__main__')
    def bad(self, f):
        before=self.vals()
        with self.assertRaises((SystemExit,ValueError,RuntimeError,OSError)): self.build(f)
        self.assertEqual(before,self.vals())
    def test_incomplete_search_page_less_than_two_percent(self):
        self.bad(lambda r,i,z,d: d['products'].pop() if r==SEARCH and i==2 and z==500 else None)
    def test_search_duplicate_equal_total(self):
        self.bad(lambda r,i,z,d:d['products'][0].update(uid=IDS[0]) if r==SEARCH and i==2 and z==500 else None)
    def test_search_route_or_total_changed(self):
        for key,value in [('partuid',44),('total',len(self.rows)+1),('slice',4)]:
            with self.subTest(key=key): self.bad(lambda r,i,z,d:d.update({key:value}) if r==SEARCH and i==2 and z==500 else None)
    def test_missing_final_continuation(self):
        self.bad(lambda r,i,z,d:d.update(nextslice=False) if r==SEARCH and i==2 and z==500 else None)
    def test_invalid_price_not_zero_or_free(self):
        for wrong in ('bad','',None,'-1','nan','1e30',True):
            with self.subTest(wrong=wrong): self.bad(lambda r,i,z,d:d['products'][0].update(price=wrong) if r==SEARCH and i==2 and z==500 else None)
    def test_home_failure_preserves_whole_version_and_recovers(self):
        def broken(r,i,z,d):
            if r==HOME and i==2: raise OSError('test source inaccessible')
        self.bad(broken);self.build();self.assertEqual(len(self.rows),json.loads((self.out/'status.json').read_bytes())['count'])
    def test_add_remove_price_and_stock_eligibility_idempotent(self):
        self.build();self.rows.pop(17);fresh=self.rows[20].copy();fresh.update(uid=100000099999,quantity='',price='123.4500');self.rows.append(fresh)
        self.rows[9]['price']='111.9000';self.rows[11]['quantity']=''
        self.build()
        def semantic():
            core=json.loads((self.out/'core.json').read_bytes()); rot=json.loads((self.out/'rotation.json').read_bytes())
            return core['d'],core['r'],json.loads((self.out/'thumbs.json').read_bytes()),rot['rows'],rot['crumbs']
        s=semantic();r=s[1];h=s[3];self.assertEqual(len({p[0] for p in r}),len(self.rows));self.assertNotIn(IDS[17],{p[0] for p in r});self.assertEqual({p[0]:p[6] for p in r}[fresh['uid']],123.45);self.assertEqual(r[9][6],111.9)
        self.assertEqual([str(p[0]) for p in r],[p[0] for p in h]);self.assertEqual(h[11][2],0);self.assertEqual(h[-1][1:],[[],0,0]);self.assertEqual([p[0] for p in s[2]],[p[0] for p in r])
        self.build();self.assertEqual(s,semantic())
    def test_damaged_optional_json_is_not_an_empty_taxonomy(self):
        self.bad(lambda r,i,z,d:d['products'][0].update(characteristics='[bad') if r==SEARCH and i==2 and z==500 else None)
    def test_corrupt_cached_credits_never_leak(self):
        p=self.out/'rotation.json';data=json.loads(p.read_bytes());data['rows'][10][1]={'bad':'credit'};p.write_text(json.dumps(data))
        self.bad(None)
    def test_held_local_writer_cannot_enter(self):
        import fcntl,os
        fd=os.open(self.out,os.O_RDONLY);self.addCleanup(os.close,fd);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        self.bad(None)
if __name__=='__main__':unittest.main()
