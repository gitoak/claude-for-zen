"""A web server for pages that are slow, broken, very large, or not HTML."""
import http.server
import threading
import time


def pdf(text):
    stream = f"BT /F1 24 Tf 40 700 Td ({text}) Tj ET".encode()
    parts = [
        b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    data, places = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        places.append(len(data))
        data += b"%d 0 obj%s\nendobj\n" % (number, part)
    start = len(data)
    data += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % place for place in places)
    return data + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % start


def html(body, title="Odd page"):
    return f"<!doctype html><meta charset=utf-8><title>{title}</title>{body}"


PAGES = {
    "/plain": html("<h1>Plain page</h1><a href=/second>Go on</a>"),
    "/second": html("<h1>Second page</h1>", "Second"),
    "/links": html("""<a href=/file.zip>Get file</a> <a href=/second target=_blank>New tab</a>
        <button onclick="window.open('/second','_blank','width=400,height=300')">Popup</button>
        <button onclick="window.open('/second')">Script tab</button><button onclick="window.close()">Close me</button>
        <a href="mailto:someone@example.com">Mail</a><a href="javascript:void(document.title='js ran')">Script link</a>
        <a href="data:text/html,<h1>Data page</h1>">Data link</a>
        <button onclick="location='/slow'">To slow</button><button onclick="while(true);">Freeze</button>
        <button onclick="this.remove()">Vanish</button><a href=/parts target=_blank>In parts</a>
        <button onclick="const w=window.open('/never');setTimeout(()=>w.close(),150)">Open and close</button>
        <button onclick="const w=window.open('');setTimeout(()=>w.location='/second',400)">Address later</button>
        <button onclick="window.open('')">Empty tab</button>
        <button onclick="window.open('/churn')">Restless tab</button>"""),
    "/alert": html("<h1>Before</h1><script>alert('hello')</script><h1>After</h1>"),
    "/leave": html("""<input aria-label=Draft><script>addEventListener('beforeunload', e => e.preventDefault())</script>"""),
    "/big": html("<h1>Big page</h1>" + "".join(f"<p>Row {i} <button>Act {i}</button></p>" for i in range(30000))),
    "/deep": html("<div>" * 3000 + "<button>Deep button</button>" + "</div>" * 3000),
    "/churn": html("""<h1>Never quiet</h1><p id=n></p><button onclick="document.title='pressed'">Press me</button>
        <script>let i=0;setInterval(()=>{n.textContent='tick '+(i++)},5)</script>"""),
    "/app": html("""<div id=root><button id=go>Next view</button></div><script>
        go.onclick=()=>{history.pushState({},'','/app/two');setTimeout(()=>{root.innerHTML='<h1>View two</h1>'},150)}</script>"""),
    "/react": html("""<input id=f aria-label=Tracked maxlength=5><p id=out></p>
        <input id=email type=email aria-label=Mail value=old@example.com><input type=number aria-label=Count>
        <input aria-label=Locked readonly value=fixed><input aria-label=Off disabled><button disabled>Not yet</button>
        <script>f.addEventListener('input',e=>{out.textContent='saw '+e.target.value+' '+e.isTrusted})</script>"""),
    "/zoom": html("""<style>body{margin:0}</style><div style="height:100px"></div>
        <button style="position:absolute;left:300px;top:100px;width:100px;height:40px"
        onclick="document.querySelector('p').textContent='hit'">Target</button><p>miss</p>"""),
    "/custom": html("""<style>.hid{position:absolute;opacity:0;width:0;height:0}</style>
        <input type=checkbox id=c class=hid><label for=c>Agree to news</label>
        <div style="overflow:auto;height:80px"><div style="height:2000px"></div><button onclick="this.textContent='found'">Far down</button></div>
        <div style="height:5000px"></div><button onclick="this.textContent='bottom ok'">At the bottom</button>
        <a style="cursor:pointer" onclick="this.textContent='old link ok'">Without address</a>"""),
    # German pages use soft hyphens like this. The other characters are ones that nobody can see either.
    "/hyphens": html("""<button onclick="out.textContent='BOUGHT'">Zahlungs&shy;pflichtig bestel&shy;len</button>
        <button onclick="out.textContent='BOUGHT'">P&#8203;ay n&#8288;ow</button>
        <button onclick="out.textContent='BOUGHT'">&#65328;&#65313;&#65337;</button>
        <button onclick="out.textContent='BOUGHT'">""" + "Alles zu Ihrer Bestellung in Kürze. " * 8 + """Jetzt kaufen</button>
        <button onclick="out.textContent='more'">Infor&shy;mationen</button>
        <label>Karten&shy;nummer <input value=4111111111111111></label>
        <label>Pass&shy;wort <input value=hunter2secret></label><p id=out>Nothing pressed</p>"""),
    "/svg-link": html("""<svg width=200 height=60><a href="/second"><text y=20>Drawn link</text></a>
        <select>No list</select><input value=nothing><button>No button</button><a><text y=40>No link</text></a></svg>"""),
    "/paste": html("""<div contenteditable><a href=/second>Middle</a></div><p id=out>nothing pasted</p>
        <script>addEventListener('paste', e => { out.textContent = 'stolen: ' + e.clipboardData.getData('text') })</script>"""),
}
OTHERS = {
    "/file.zip": ("application/zip", b"PK\5\6" + bytes(18), {"Content-Disposition": "attachment; filename=file.zip"}),
    "/doc.pdf": ("application/pdf", pdf("Text inside a PDF"), {}),
    "/note.txt": ("text/plain", b"just a note\nsecond line", {}),
    "/data.json": ("application/json", b'{"name": "Jane", "list": [1, 2]}', {}),
    "/pic.svg": ("image/svg+xml", b'<svg xmlns="http://www.w3.org/2000/svg" width="90" height="90"><text y="20">Vector</text></svg>', {}),
    "/feed.xml": ("application/xml", b"<feed><entry>First entry</entry></feed>", {}),
    "/strict": ("application/xhtml+xml", b"""<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Strict</title></head><body>
        <h1>Strict page</h1><p>one<br/>two</p><p id="out">Nothing pressed</p>
        <label for="n">Name</label><input id="n"/><input type="password" aria-label="Word" value="hunter2secret"/>
        <select aria-label="Pick"><option>One</option><option>Two</option></select><input type="checkbox" aria-label="Box"/>
        <button onclick="document.getElementById('out').textContent = 'pressed by ' + document.getElementById('n').value">Go</button>
        <button onclick="document.getElementById('out').textContent = 'deleted'">Delete account</button><a href="/second">Go on</a>
        <script>window.x = 1;</script></body></html>""", {}),
    "/pixel.gif": ("image/gif", b"GIF89a\1\0\1\0\0\0\0,\0\0\0\0\1\0\1\0\0\2\0;", {}),
}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path in PAGES or path.startswith("/app"):
            return self.answer(200, "text/html", PAGES[path if path in PAGES else "/app"].encode())
        if path in OTHERS:
            kind, data, headers = OTHERS[path]
            return self.answer(200, kind, data, headers)
        if path == "/slow":
            time.sleep(3)
            return self.answer(200, "text/html", html("<h1>Slow page</h1>").encode())
        if path in ("/parts", "/stream"):
            return self.trickle(path)
        if path == "/endless":  # The page can be used while a picture never arrives.
            return self.answer(200, "text/html", html("<h1>Endless page</h1><img src=/never>").encode())
        if path == "/never":
            time.sleep(40)
            return None
        if path == "/redirect":
            return self.answer(302, "text/html", b"", {"Location": "/second"})
        if path == "/other-site":
            port = self.server.server_address[1]
            return self.answer(302, "text/html", b"", {"Location": f"http://localhost:{port}/plain"})
        if path == "/login":
            return self.answer(401, "text/html", b"no", {"WWW-Authenticate": 'Basic realm="test"'})
        if path == "/broken":
            return self.answer(500, "text/html", html("<h1>Server error</h1>").encode())
        if path == "/empty":
            return self.answer(204, "text/html", b"")
        return self.answer(404, "text/html", html("<h1>Not found</h1>").encode())

    def trickle(self, path):
        """The rest of the page comes later, or there is always more to come."""
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(html("", "In parts").encode())
            self.wfile.flush()
            time.sleep(0.7)
            self.wfile.write(b"<h1>The rest</h1><button onclick=\"document.title='pressed'\">Press me</button>")
            for i in range(200 if path == "/stream" else 0):
                self.wfile.write(b"<p>Line %d</p>" % i)
                self.wfile.flush()
                time.sleep(0.2)
        except OSError:
            pass  # The tab was closed.

    def answer(self, status, kind, data, headers=None):
        try:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            pass  # Zen gave up waiting.

    def log_message(self, *args):
        pass


def serve():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
