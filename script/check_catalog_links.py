"""Distribution-only availability check. Opt in explicitly; HTTPS HEAD metadata only."""
import argparse, sys
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fixer import catalog
from fixer.downloader import resolve_url

def allowed(url):
    p=urlsplit(url)
    return p.scheme=="https" and p.hostname in {"github.com","release-assets.githubusercontent.com","objects.githubusercontent.com"} and p.port in (None,443) and p.username is None and p.password is None

class GitHubHeaders(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not allowed(newurl): raise ValueError("Unapproved catalog redirect")
        return Request(newurl,method="HEAD",headers={"User-Agent":"MoBox-release-check"})

def check(request):
    found=set(); errors=[]
    for app in catalog.APPS:
        if app.kind=="installed":
            if app.url or app.asset or app.arch_assets or app.repo: errors.append((app.key, "unexpected external link"))
            continue
        for abis in (["armeabi-v7a"],["arm64-v8a"]):
            try:
                url,_=resolve_url(app,abis)
                if not allowed(url):raise ValueError("Not an approved delivery host")
                if url in found:continue
                with request(Request(url,method="HEAD",headers={"User-Agent":"MoBox-release-check"}),timeout=30) as resp:
                    if not allowed(resp.geturl()) or not 200<=resp.status<300:raise ValueError("Unavailable or unexpected response")
                found.add(url)
            except Exception as e: errors.append((app.key, type(e).__name__))
    return len(found),errors
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--online",action="store_true");a=p.parse_args()
    if not a.online:p.error("Explicit --online is required; source checks do not contact providers.")
    n,errors=check(build_opener(GitHubHeaders()).open)
    for app,why in errors:print(f"{app}: {why}",file=sys.stderr)
    print(f"{n} distinct artifact URLs resolved; {len(errors)} validation failures. No payloads fetched.")
    raise SystemExit(bool(errors))
