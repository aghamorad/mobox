"""Loopback-only test double. No ADB/discovery/settings/network clients."""
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
token=os.environ["MOBOX_SESSION_TOKEN"]
serial="192.0.2.1:5555"
class B(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def reply(self,obj,code=200):
        b=json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length",str(len(b)));self.end_headers();self.wfile.write(b)
    def valid(self):return self.headers["Authorization"]=="Bearer "+token
    def do_GET(self):
        if not self.valid():return self.reply({"ok":False},401)
        if self.path!="/api/status": return self.reply({"ok":False},404)
        self.reply({"version":"2.3.1","commit":"fixture","lan_ip":"127.0.0.1","connected":True,"serial":serial,
                "busy":False,"progress":{"step":0,"total":1,"label":"fixture ready"},"logs":[],"apps":[],"bloat":[]})
    def do_POST(self):
        if not self.valid(): return self.reply({"ok":False},401)
        if self.headers.get("Content-Type")!="application/json":return self.reply({"ok":False},400)
        if self.path=="/api/quiesce": return self.reply({"ok":True})
        if self.path!="/api/action":return self.reply({"ok":False},404)
        obj=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.reply({"ok":obj=={"kind":"key","serial":serial,"key":"OK"},"message":"Fake TV confirmed"})

server=HTTPServer(("127.0.0.1",0),B)
Path('requests-fixture-owner.pid').write_text(str(os.getpid()))
print(f"MOBOX_READY {server.server_port}",flush=True)
server.serve_forever()
