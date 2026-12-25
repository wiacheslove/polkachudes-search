import importlib.util, tempfile, unittest
from pathlib import Path
from unittest.mock import Mock
path = Path(__file__).resolve().parents[1] / "scripts/index_ci.py"
spec = importlib.util.spec_from_file_location("ci", path)
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)
class SchedulerSafety(unittest.TestCase):
    def setUp(self):
        self.base = dict(REARM="v1", GITHUB_REPOSITORY=ci.REPO, GITHUB_REF="refs/heads/main",
                         GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_RUN_ATTEMPT="1", BUILD_FINISHED="100")
    def test_one_successful_dispatch(self):
        call = Mock(return_value="accepted")
        self.assertEqual("accepted", ci.rearm(self.base, 3100, call, lambda *_:'dispatch')); call.assert_called_once_with()
    def test_wrong_scope_and_retry_do_not_chain(self):
        for k,v in (("REARM",""), ("GITHUB_REPOSITORY","fork/repo"),("GITHUB_REF","refs/heads/dev"),
                    ("GITHUB_EVENT_NAME","pull_request"),("GITHUB_RUN_ATTEMPT","2")):
            with self.subTest(k=k):
                call=Mock(); ci.rearm({**self.base,k:v},3100,call); call.assert_not_called()
    def test_timing_and_missing_stamp(self):
        for stamp, now in (("",3100),("0",3100),("100",150),("100",200000)):
            call=Mock()
            with self.assertRaises(ValueError): ci.rearm({**self.base,"BUILD_FINISHED":stamp},now,call)
            call.assert_not_called()
    def test_unknown_not_retried(self):
        call=Mock(side_effect=TimeoutError("unknown"))
        with self.assertRaises(TimeoutError): ci.rearm(self.base,3100,call,lambda *_:'dispatch')
        call.assert_called_once_with()
    def test_delivery_readback_and_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            want={}
            for key in ci.PATHS:
                b=key.encode(); (Path(tmp)/key).write_bytes(b); want[ci.PAGES+key]=ci.hashlib.sha256(b).hexdigest()
            self.assertEqual(set(ci.PATHS),set(ci.delivery(tmp,0,lambda:0,lambda _:None,want.__getitem__)))
            want[ci.PAGES+"thumbs.json"]="stale"
            with self.assertRaisesRegex(RuntimeError,"thumbs.json"):
                ci.delivery(tmp,0,lambda:0,lambda _:None,want.__getitem__)
class PagesRoute(unittest.TestCase):
    rev="a"*40
    info={"build_type":"legacy", "source":{"branch":"main","path":"/docs"}, "html_url":ci.PAGES}
    def control(self,info=None,last=None,head=None,exception=False):
        trace=[]
        def api(path,post=False):
            trace.append((path,post))
            if post and exception: raise TimeoutError("unknown")
            return {"/pages":self.info if info is None else info,
                    "/pages/builds/latest":{} if last is None else last, "/pages/builds":{"http":201}}[path]
        go=lambda:ci.repair_pages(self.rev,api=api,current=lambda:head or self.rev,now=lambda:1000,claim=lambda _:True)
        return go,trace
    def test_one_missing_revision(self):
        go,trace=self.control(last={"commit":"b"*40,"status":"built","created_at":"1970-01-01T00:00:30Z"})
        self.assertIn("201",go());self.assertEqual([i for i in trace if i[1]],[("/pages/builds",True)])
    def test_no_wrong_site_revision_busy_or_throttle(self):
        for val in ({"info":{}},{"info":{**self.info,"source":{"path":"/","branch":"main"}}},
                    {"info":{**self.info,"html_url":"https://example.com/"}},
                    {"head":"b"*40},{"last":{"commit":self.rev}},
                    {"last":{"status":"building"}},{"last":{"status":"queued"}}, {"last":{"status":"unknown"}},
                    {"last":{"status":"built","created_at":"1970-01-01T00:16:05Z"}},
                    {"last":{"status":"built","created_at":"not a date"}}):
            with self.subTest(val=val):
                go,trace=self.control(**val); self.assertIn("no request",go());self.assertFalse(any(i[1] for i in trace))
    def test_unknown_create_not_retried(self):
        go,trace=self.control(exception=True)
        with self.assertRaises(TimeoutError): go()
        self.assertEqual(len([i for i in trace if i[1]]),1)
if __name__ == "__main__": unittest.main()
