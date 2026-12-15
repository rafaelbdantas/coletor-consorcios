from crawler import seeds, in_scope, canonical, looks_file, safe_name, Collector
import fitz
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
import sys
import crawler

def test_seeds():
    assert len(seeds())==42
    assert any('2930501' in u for _,u in seeds())
def test_scope():
    u=dict(seeds())['bahia/290070']
    assert in_scope(u,u,[])
    assert not in_scope(u.replace('290070','290320'),u,[])
    assert not in_scope('https://example.org/',u,[])
    assert in_scope('https://example.org/entity/123/file.pdf',u,['https://example.org/entity/123'])
    assert not in_scope('https://example.org/entity/1234/file.pdf',u,['https://example.org/entity/123'])
def test_links():
    assert looks_file('https://example.org/doc/1/file')
    assert canonical('https://EXAMPLE.org/#/home').endswith('#/home')
    assert safe_name('CON.pdf')=='_CON.pdf'
def test_download(tmp_path):
    doc=fitz.open(); page=doc.new_page(); page.insert_text((50,50),'Documento de teste'); pdf=doc.tobytes(); doc.close()
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path=='/robots.txt': content=b'User-agent: *\nAllow: /'; ct='text/plain'
            elif self.path=='/': content=b'<html><a href="/doc/file">PDF</a><a href="https://example.org/transparencia">Portal</a></html>'; ct='text/html'
            else: content=pdf; ct='application/pdf'
            self.send_response(200); self.send_header('Content-Type',ct); self.end_headers(); self.wfile.write(content)
    server=HTTPServer(('127.0.0.1',0),Handler); Thread(target=server.serve_forever,daemon=True).start()
    try:
        c=Collector(tmp_path,delay=1); u=f'http://127.0.0.1:{server.server_port}/'; c.run('test',u,True); assert c.db.execute("SELECT count(*) FROM queue WHERE status='candidate'").fetchone()[0]==1
        c.db.execute("UPDATE queue SET status='pending' WHERE status='candidate'"); c.db.commit(); c.run('test',u)
        assert c.db.execute('SELECT count(*) FROM documents').fetchone()[0]==1
        assert c.db.execute('SELECT count(*) FROM external').fetchone()[0]==1
        assert len(list((tmp_path/'02-PDFs-Para-IA').rglob('*.pdf')))==1
    finally: server.shutdown(); server.server_close()


def test_pdf_only_resumes_other_formats_when_disabled(tmp_path, monkeypatch):
    with fitz.open() as doc:
        doc.new_page()
        pdf = doc.tobytes()
    responses = {
        '/robots.txt': ('text/plain', b'User-agent: *\nAllow: /'),
        '/': ('text/html', b'<a href="/publicacoes?pagina=3">Publicacoes</a>'),
        '/publicacoes?pagina=3': ('text/html', b'<a href="/ficha">Ficha</a>'),
        '/ficha': ('text/html', b'<a href="/anexo">PDF</a><a href="/nota.txt">Texto</a>'),
        '/anexo': ('application/octet-stream', pdf),
        '/nota.txt': ('text/plain', b'Outro formato'),
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            content_type, body = responses[self.path]
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        seed = f'http://127.0.0.1:{server.server_port}/'
        monkeypatch.setattr(crawler, 'seeds', lambda: [('test', seed)])
        monkeypatch.setattr(Collector, 'throttle', lambda self, url: None)
        args = ['crawler.py', 'download', '--out', str(tmp_path)]
        try:
            monkeypatch.setattr(sys, 'argv', args + ['--pdf-only'])
            crawler.main()
            db = Collector(tmp_path).db
            try:
                assert db.execute('SELECT url FROM documents').fetchall() == [(seed + 'anexo',)]
                assert db.execute('SELECT status FROM queue WHERE url=?', (seed + 'nota.txt',)).fetchone() == ('skipped_non_pdf',)
                monkeypatch.setattr(sys, 'argv', args)
                crawler.main()
                assert db.execute('SELECT url FROM documents ORDER BY url').fetchall() == [(seed + 'anexo',), (seed + 'nota.txt',)]
            finally:
                db.close()
        finally:
            server.shutdown()
            thread.join()
