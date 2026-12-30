"""Transport checks for this repository's only index publisher; no Tilda writes."""
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime
import sys
import time
from urllib import request, error

REPO = "wiacheslove/polkachudes-search"
WORKFLOW = "build.yml"
PATHS = ("core.json", "thumbs.json", "status.json", "rotation.json")
PAGES = "https://wiacheslove.github.io/polkachudes-search/"
API = "https://api.github.com/repos/" + REPO
class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None
OPEN = request.build_opener(NoRedirect()).open

def rearm(env, now, post, check_timer=None):
    # Never retry a dispatch, including a timeout with unknown result. Cron rescues.
    if env.get("REARM") != "v1":
        return "disabled"
    if (env.get("GITHUB_REPOSITORY") != REPO or
            env.get("GITHUB_REF") != "refs/heads/main" or
            env.get("GITHUB_EVENT_NAME") not in ("schedule", "workflow_dispatch") or
            env.get("GITHUB_RUN_ATTEMPT") != "1"):
        return "out-of-scope"
    stamp = env.get("BUILD_FINISHED", "")
    if not stamp.isascii() or not stamp.isdecimal() or int(stamp) < 1:
        raise ValueError("no trustworthy build-finish stamp; cron will rescue")
    if not 49 * 60 <= now - int(stamp) <= 8 * 3600:
        raise ValueError("minimum elapsed guard failed; cron remains independent")
    # The previous job finished_at bounds elapsed time but does not prove the platform's wait start.
    # Read current protected environment and recent runs; native pending-deployment evidence is verified on release.
    decision = (check_timer or timer_gate)(env, now)
    if decision != "dispatch": return decision
    return post()

def stamp_seconds(text):
    value=datetime.fromisoformat(text.replace("Z","+00:00"))
    if value.tzinfo is None: raise ValueError("missing timezone")
    return value.timestamp()

def gh_json(path, payload=None, expected=200):
    q=request.Request(API+path, data=None if payload is None else json.dumps(payload).encode(),
                      method="GET" if payload is None else "POST",
                      headers={"Accept":"application/vnd.github+json","Content-Type":"application/json",
                               "X-GitHub-Api-Version":"2022-11-28",
                               "Authorization":"Bearer "+os.environ["GH_TOKEN"]})
    with OPEN(q,timeout=12) as r:
        if r.status!=expected: raise ValueError("unexpected GitHub status")
        # The 20-run history includes full commit metadata and can exceed 256 KiB.
        limit = 1048576 if path == "/actions/workflows/build.yml/runs?branch=main&per_page=20" else 262144
        body=r.read(limit + 1)
        if len(body)>limit: raise ValueError("GitHub metadata oversized")
        return json.loads(body)

def timer_gate(env, now, get=gh_json):
    info=get("/environments/catalog-index-50m")
    if info.get("name")!="catalog-index-50m": return "no dispatch: environment unverified"
    rules=info.get("protection_rules",[])
    delays=[r for r in rules if r.get("type")=="wait_timer"]
    if len(delays)!=1 or delays[0].get("wait_timer")!=50 or any(r.get("type") not in ("wait_timer","branch_policy") for r in rules):
        return "no dispatch: native wait protection changed"
    policy=info.get("deployment_branch_policy",{})
    if policy!={"protected_branches":False,"custom_branch_policies":True}:
        return "no dispatch: main-only branch policy unverified"
    branch=get("/environments/catalog-index-50m/deployment-branch-policies")
    entries=branch.get("branch_policies",[])
    if branch.get("total_count")!=1 or len(entries)!=1 or entries[0].get("name")!="main" or entries[0].get("type","branch")!="branch":
        return "no dispatch: main-only branch rule unverified"
    run_id=env.get("GITHUB_RUN_ID","")
    number=env.get("GITHUB_RUN_NUMBER","")
    if not (run_id.isascii() and run_id.isdecimal() and number.isascii() and number.isdecimal()):
        return "no dispatch: current run identity missing"
    runs=get("/actions/workflows/build.yml/runs?branch=main&per_page=20").get("workflow_runs",[])
    if not any(str(r.get("id"))==run_id and str(r.get("run_number"))==number for r in runs):
        return "no dispatch: current run no longer recent"
    active={"queued","pending","requested","waiting","in_progress"}
    for r in runs:
        if int(r["run_number"])>int(number):
            age=now-stamp_seconds(r["created_at"])
            if age<0: return "no dispatch: future run timestamp"
            if age<55*60 and (r.get("status") in active or
                    (r.get("status")=="completed" and r.get("conclusion")=="success")):
                return "no dispatch: newer cron/manual/continuation run already handling refresh"
    return "dispatch"

def dispatch():
    req = request.Request(API + "/actions/workflows/" + WORKFLOW + "/dispatches",
                          data=b'{"ref":"main"}', method="POST",
                          headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                                   "Content-Type": "application/json", "Accept": "application/vnd.github+json",
                                   "X-GitHub-Api-Version": "2022-11-28"})
    with OPEN(req, timeout=12) as resp:
        if resp.status not in (200,204):
            raise RuntimeError("unexpected dispatch status: " + str(resp.status))
        return "single dispatch accepted HTTP " + str(resp.status)

def sha(url):
    h = hashlib.sha256()
    n = 0
    with OPEN(request.Request(url, headers={"User-Agent": "PolkaCatalog-Readback/1",
                                           "Cache-Control": "no-cache"}), timeout=8) as r:
        if r.status != 200:
            raise ValueError("not HTTP 200")
        while True:
            block = r.read(131072)
            if not block:
                break
            n += len(block)
            if n > 16 * 1024 * 1024:
                raise ValueError("unexpected payload size")
            h.update(block)
    return h.hexdigest()

def delivery(base="docs", timeout=780, clock=time.monotonic, sleep=time.sleep, read=sha):
    from pathlib import Path
    want = {p: hashlib.sha256((Path(base) / p).read_bytes()).hexdigest() for p in PATHS}
    deadline = clock() + timeout
    while True:
        # Test canonical, not an artificial cache-busted URL. All four must agree.
        missing = []
        for p in ("status.json", "rotation.json", "core.json", "thumbs.json"):
            try:
                if read(PAGES + p) != want[p]:
                    missing.append(p)
            except (OSError, ValueError):
                missing.append(p)
            if missing:
                break
        if not missing:
            return want
        if clock() >= deadline:
            raise RuntimeError("canonical Pages readback incomplete: " + ", ".join(missing))
        sleep(min(20, max(0, deadline - clock())))

def pages_api(path, post=False):
    # Fixed GitHub host/routes, step-only repository token, redirects prohibited.
    if path not in ("/pages", "/pages/builds/latest", "/pages/builds") or (post != (path == "/pages/builds")):
        raise ValueError("invalid Pages operation")
    q = request.Request(API + path, method="POST" if post else "GET",
                        headers={"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28",
                                 "Authorization":"Bearer " + os.environ["GH_TOKEN"]})
    try:
        with OPEN(q, timeout=12) as r:
            if post:
                if r.status != 201: raise ValueError("unexpected Pages request status")
                return {"http":r.status}
            if r.status != 200: raise ValueError("unexpected Pages metadata status")
            body = r.read(32769)
            if len(body)>32768: raise ValueError("Pages metadata oversized")
            return json.loads(body)
    except error.HTTPError as e:
        if not post and path=="/pages/builds/latest" and e.code==404: return {}
        raise

def current_main():
    r = subprocess.run(["git","ls-remote","https://github.com/" + REPO + ".git","refs/heads/main"],
                       check=True, capture_output=True, text=True, timeout=16)
    return r.stdout.split()[0]

def claim_revision(expected, api=gh_json):
    # Creation of the same fixed Git ref is an atomic uniqueness claim across
    # processes, runner replacements and reruns. It is NOT proof of a Pages POST.
    # Any existing/unknown/malformed claim is readback-only; never delete a marker.
    ref="refs/tags/pc-index-pages-attempt/"+expected
    try:
        result=api("/git/refs",payload={"ref":ref,"sha":expected},expected=201)
    except (OSError,ValueError):
        return False
    return (result.get("ref")==ref and result.get("object",{}).get("sha")==expected
            and result.get("object",{}).get("type")=="commit")

def repair_pages(expected, api=pages_api, current=current_main, now=time.time, claim=claim_revision):
    if not re.fullmatch(r"[0-9a-f]{40}",expected): raise ValueError("missing exact candidate commit")
    info = api("/pages")
    if (info.get("build_type")!="legacy" or info.get("source")!={"branch":"main","path":"/docs"}
            or str(info.get("html_url","")).rstrip("/")!=PAGES.rstrip("/")):
        return "no request: different or unverified Pages source"
    last=api("/pages/builds/latest")
    if last:
        if last.get("commit")==expected: return "no request: Pages already recorded this revision"
        if last.get("status") not in ("built","errored"): return "no request: active or unverified Pages build"
        stamp=last.get("created_at","")
        try: age=now()-datetime.fromisoformat(stamp.replace("Z","+00:00")).timestamp()
        except (TypeError,ValueError,AttributeError): return "no request: previous build age unknown"
        if age < 360: return "no request: provider budget or future timestamp"
    if current()!=expected: return "no request: main advanced"
    # Only a verified new claim may issue one POST. A previously attempted or
    # unknown claim (including creator crash before POST) remains readback-only.
    if not claim(expected): return "no request: existing or unknown attempt marker; readback-only"
    if current()!=expected: return "no request: main advanced after claim; marker retained"
    receipt=api("/pages/builds",post=True)
    return "requested existing Pages build HTTP " + str(receipt["http"])

def deliver_or_repair(expected):
    try:
        return {"canonical_pages":delivery(timeout=70),"request":"unnecessary"}
    except RuntimeError:
        pass
    result="not requested"
    try:
        result=repair_pages(expected)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:
        result="Pages operation unavailable or unknown ("+type(e).__name__+"); no retry"
    emit(result)
    return {"canonical_pages":delivery(timeout=720),"request":result}

def emit(value):
    value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    print(value, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            print("\n    " + value, file=f)

if __name__ == "__main__":
    if sys.argv[1:] == ["rearm"]:
        emit(rearm(os.environ, int(time.time()), dispatch))
    elif sys.argv[1:] == ["publish-readback"]:
        emit(deliver_or_repair(os.environ["EXPECTED"]))
    elif sys.argv[1:] == ["delivery"]:
        emit({"canonical_pages": delivery()})
    else:
        raise SystemExit("expected delivery | rearm")
