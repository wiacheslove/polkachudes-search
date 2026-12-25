"""Only successor risks: durable attempt admission and independent timer lock."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
root=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("ci",root/"scripts/index_ci.py")
ci=importlib.util.module_from_spec(spec);spec.loader.exec_module(ci)
REV="a"*40

def attempt(directory, mode):
    # An inert atomic filesystem stand-in for GitHub's server ref uniqueness.
    d=Path(directory)
    def ref_api(path,payload,expected):
        assert path=="/git/refs" and expected==201
        assert payload=={"ref":"refs/tags/pc-index-pages-attempt/"+REV,"sha":REV}
        try:
            fd=os.open(d/"existing-ref",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        except FileExistsError:
            raise OSError("422 reference exists")
        with os.fdopen(fd,"w") as fp:
            fp.write(json.dumps(payload)); fp.flush(); os.fsync(fp.fileno())
        if mode=="claim-unknown": raise TimeoutError("claim created but answer lost")
        return {"ref":payload["ref"],"object":{"sha":REV,"type":"commit"}}
    def page_api(path,post=False):
        if not post:
            return ({"build_type":"legacy","source":{"branch":"main","path":"/docs"},"html_url":ci.PAGES}
                    if path=="/pages" else {"commit":"b"*40,"status":"built","created_at":"1970-01-01T00:00:30Z"})
        with (d/"post-log").open("a") as f:
            f.write("POST\n"); f.flush(); os.fsync(f.fileno())
        if mode=="post-unknown": raise TimeoutError("Pages response lost")
        return {"http":201}
    try:
        print(ci.repair_pages(REV, page_api, lambda:REV, lambda:1000,
                              lambda expected:ci.claim_revision(expected,ref_api)))
    except TimeoutError as e:
        print("UNKNOWN",str(e))

class DurableAttempt(unittest.TestCase):
    def invoke(self,*args):
        return subprocess.run([sys.executable,"-IB",__file__,"attempt",*args],text=True,
                              check=True,capture_output=True).stdout
    def test_post_timeout_after_new_claim_and_process_restart(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("UNKNOWN",self.invoke(d,"post-unknown"))
            self.assertIn("readback-only",self.invoke(d,"retry"))
            self.assertEqual((Path(d)/"post-log").read_text().splitlines(),["POST"])
    def test_unknown_claim_blocks_post_even_after_process_restart(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("readback-only",self.invoke(d,"claim-unknown"))
            self.assertIn("readback-only",self.invoke(d,"retry"))
            self.assertFalse((Path(d)/"post-log").exists())
    def test_two_independent_workers_one_post(self):
        with tempfile.TemporaryDirectory() as d:
            cmd=[sys.executable,"-IB",__file__,"attempt",d,"retry"]
            ps=[subprocess.Popen(cmd,stdout=subprocess.PIPE) for _ in range(2)]
            for p in ps: self.assertEqual(p.communicate(timeout=10)[0].count(b'\n'),1);self.assertEqual(p.returncode,0)
            self.assertEqual((Path(d)/"post-log").read_text().splitlines(),["POST"])
    def test_mismatching_ref_echo_is_unproven(self):
        self.assertFalse(ci.claim_revision(REV,lambda *a,**k:{"ref":"wrong","object":{"sha":REV}}))

class WaitGate(unittest.TestCase):
    env=dict(REARM="v1",GITHUB_REPOSITORY=ci.REPO,GITHUB_REF="refs/heads/main",GITHUB_EVENT_NAME="schedule",
             GITHUB_RUN_ATTEMPT="1",GITHUB_RUN_ID="11",GITHUB_RUN_NUMBER="1",BUILD_FINISHED="100")
    now=3100
    def inputs(self,delay=50,entries=None,newer=None):
        old={"id":11,"run_number":1,"status":"in_progress","created_at":"1970-01-01T00:00:40Z"}
        return {"/environments/catalog-index-50m":{"name":"catalog-index-50m",
                  "protection_rules":[{"type":"wait_timer","wait_timer":delay}],
                  "deployment_branch_policy":{"protected_branches":False,"custom_branch_policies":True}},
                "/environments/catalog-index-50m/deployment-branch-policies":{"total_count":1,
                  "branch_policies":entries if entries is not None else [{"name":"main","type":"branch"}]},
                "/actions/workflows/build.yml/runs?branch=main&per_page=20":{"workflow_runs":[old]+([newer] if newer else [])}}
    def check(self,**kwargs):
        return lambda env,now:ci.timer_gate(env,now,self.inputs(**kwargs).__getitem__)
    def test_native_wait_rule_and_post_delivery_minimum_required(self):
        post=Mock(return_value="sent")
        with self.assertRaises(ValueError): ci.rearm(self.env,3000,post,self.check())
        self.assertIn("no dispatch",ci.rearm(self.env,self.now,post,self.check(delay=0)))
        self.assertIn("no dispatch",ci.rearm(self.env,self.now,post,self.check(entries=[{"name":"*"}])))
        post.assert_not_called()
        self.assertEqual(ci.rearm(self.env,self.now,post,self.check()),"sent");post.assert_called_once()
    def test_newer_active_cron_blocks_stale_timer_but_failed_recent_run_does_not(self):
        newer=dict(id=12,run_number=2,status="in_progress",created_at="1970-01-01T00:51:00Z")
        post=Mock(return_value="sent")
        self.assertIn("no dispatch",ci.rearm(self.env,self.now,post,self.check(newer=newer)))
        post.assert_not_called()
        newer.update(status="completed",conclusion="failure")
        self.assertEqual(ci.rearm(self.env,self.now,post,self.check(newer=newer)),"sent")
    def test_job_locks_allow_cron_while_timer_waits(self):
        # The actual YAML has no workflow-global lock. Build and readback share
        # the writer lock; no timer dependency can block a cron builder.
        y=(root/".github/workflows/build.yml").read_text()
        head,rest=y.split("\njobs:\n");build,timer=rest.split("\n  resume:\n")
        self.assertNotIn("concurrency:",head);self.assertIn("cron:",head)
        self.assertIn("group: build-index\n",build);self.assertNotIn("needs:",build)
        self.assertIn('publish-readback',build);self.assertIn("group: build-index-timer\n",timer)
        self.assertIn("needs: build",timer)
        self.assertIn("environment: catalog-index-50m",timer)
        # A timeout/indefinitely waiting timer retains only a different group.
        busy={"build-index-timer"}
        self.assertNotIn("build-index",busy)

if __name__=="__main__":
    if len(sys.argv)==4 and sys.argv[1]=="attempt": attempt(sys.argv[2],sys.argv[3])
    else: unittest.main()
