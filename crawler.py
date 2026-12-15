"""Local, resumable, conservative public-document crawler. No AI services."""
import argparse, csv, hashlib, json, re, sqlite3, time, shutil, subprocess, os
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qs, unquote
from urllib.robotparser import RobotFileParser
import requests
from bs4 import BeautifulSoup
import fitz

ROOT=Path(__file__).resolve().parent
AGENT='ConsorciosDocumentCollector/0.1'
EXT={'.pdf','.doc','.docx','.xls','.xlsx','.csv','.odt','.ods','.rtf','.txt','.zip','.png','.jpg','.jpeg','.tif','.tiff','.ppt','.pptx'}
LINKWORDS=re.compile(r'transpar[eê]ncia|licita|di[aá]rio oficial|portal|cons[oó]rcio|download|documento|publica',re.I)
def seeds():
    d=json.loads((ROOT/'portals.json').read_text()); out=[]
    for name,url in d['ceara'].items(): out.append(('ceara/'+name,url))
    for code in d['bahia']: out.append(('bahia/'+code,'https://www5.saude.ba.gov.br/obr/consorcios/index.php?menu=consorcio&COD_IBGE='+code))
    return out

def canonical(url):
    p=urlsplit(url); return urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path or '/',p.query,p.fragment if p.fragment.startswith('/') else ''))
def host(url): return (urlsplit(url).hostname or '').lower().removeprefix('www.')
def looks_file(url):
    path=urlsplit(url).path.lower(); return Path(path).suffix in EXT or path.endswith('/file')
def safe_name(s):
    s=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',unquote(s)).strip(' .')[:130] or 'documento'
    if s.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}: s='_'+s
    return s

def in_scope(url,seed,approved):
    p=urlsplit(url)
    if p.scheme not in ('http','https') or p.username or p.password: return False
    if host(url)==host(seed):
        if 'saude.ba.gov.br' in host(seed):
            code=parse_qs(urlsplit(seed).query).get('COD_IBGE',[])
            if p.path.startswith('/obr/consorcios/') and parse_qs(p.query).get('COD_IBGE',[])==code: return True
            if parse_qs(p.query).get('COD_IBGE'): return False
        else: return True
    for prefix in approved:
        a=urlsplit(prefix)
        if host(url)==host(prefix) and (p.path==a.path or p.path.startswith(a.path.rstrip('/')+'/')) and all(parse_qs(p.query).get(k)==v for k,v in parse_qs(a.query).items()): return True
    return False

class Collector:
    def __init__(self,out,delay=1.5,browser=False,max_pages=0):
        self.out=Path(out).resolve(); self.out.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.out/'state.sqlite'); self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''CREATE TABLE IF NOT EXISTS queue(entity TEXT,url TEXT,source TEXT,status TEXT DEFAULT 'pending',detail TEXT DEFAULT '',PRIMARY KEY(entity,url)); CREATE TABLE IF NOT EXISTS external(entity TEXT,url TEXT,source TEXT,label TEXT,PRIMARY KEY(entity,url)); CREATE TABLE IF NOT EXISTS documents(entity TEXT,url TEXT,source TEXT,sha256 TEXT,original TEXT,pdf TEXT,quality TEXT,PRIMARY KEY(entity,url)); CREATE TABLE IF NOT EXISTS observations(entity TEXT,url TEXT,issue TEXT,PRIMARY KEY(entity,url,issue));''')
        self.session=requests.Session(); self.session.headers['User-Agent']=AGENT; self.delay=max(delay,1); self.last={}; self.robots={}; self.browser=browser; self.max_pages=max_pages
        config=self.out/'approved_sources.json'; self.approved=json.loads((config if config.exists() else ROOT/'approved_sources.json').read_text()); self.db.execute("UPDATE queue SET status='pending' WHERE status='running'"); self.db.commit()
    def add(self,e,u,s): self.db.execute('INSERT OR IGNORE INTO queue(entity,url,source) VALUES(?,?,?)',(e,canonical(u),s))
    def observe(self,e,u,msg): self.db.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?)',(e,u,msg))
    def throttle(self,u):
        h=host(u); time.sleep(max(0,self.delay-(time.monotonic()-self.last.get(h,0)))); self.last[h]=time.monotonic()
    def allowed(self,u):
        p=urlsplit(u); origin=p.scheme+'://'+p.netloc
        if origin not in self.robots:
            self.throttle(u); r=self.session.get(origin+'/robots.txt',timeout=20,allow_redirects=False)
            if r.status_code==404: self.robots[origin]=None
            elif r.status_code==200:
                rp=RobotFileParser(); rp.parse(r.text.splitlines()); self.robots[origin]=rp
                self.delay=max(self.delay,rp.crawl_delay(AGENT) or 0)
            else: raise RuntimeError('robots.txt indisponível: '+str(r.status_code))
        rp=self.robots[origin]; return rp is None or rp.can_fetch(AGENT,u)
    def fetch(self,u,e,seed,approved):
        for _ in range(6):
            if not in_scope(u,seed,approved): raise RuntimeError('redirecionamento fora do escopo: '+u)
            if not self.allowed(u): raise RuntimeError('bloqueado por robots.txt')
            for attempt in range(3):
                self.throttle(u)
                try: r=self.session.get(u,timeout=(15,60),stream=True,allow_redirects=False)
                except requests.RequestException:
                    if attempt==2: raise
                    time.sleep(2**attempt); continue
                if r.status_code in (429,500,502,503,504):
                    wait=r.headers.get('Retry-After',''); code=r.status_code; r.close()
                    if attempt==2 or code==429: raise RuntimeError(f'HTTP {code}; respeitar Retry-After {wait}; reprocessar depois')
                    time.sleep(2**attempt); continue
                break
            if r.is_redirect:
                u=urljoin(u,r.headers['Location']); r.close(); continue
            try: r.raise_for_status()
            except Exception: r.close(); raise
            return r,u
        raise RuntimeError('excesso de redirecionamentos')
    def links(self,e,u,html,seed,approved):
        soup=BeautifulSoup(html,'html.parser')
        for a in soup.select('a[href], iframe[src], embed[src], object[data]'):
            raw=a.get('href') or a.get('src') or a.get('data');
            if not raw: continue
            target=canonical(urljoin(u,raw)); label=a.get_text(' ',strip=True)[:300]
            if urlsplit(target).scheme not in ('http','https'): continue
            if re.search(r'logout|/login|/admin|delete|excluir|/wp-admin',urlsplit(target).path,re.I): continue
            if in_scope(target,seed,approved): self.add(e,target,u)
            elif host(target)!=host(u) and (looks_file(target) or LINKWORDS.search(label+' '+target)):
                self.db.execute('INSERT OR IGNORE INTO external VALUES(?,?,?,?)',(e,target,u,label))
            elif looks_file(target) or LINKWORDS.search(label+' '+target): self.db.execute('INSERT OR IGNORE INTO external VALUES(?,?,?,?)',(e,target,u,label))
        if soup.select('form, button[onclick], select, [data-url]'): self.observe(e,u,'Controles dinâmicos/filtros: revisar cobertura manualmente')
        return soup
    def render(self,u,seed,approved):
        from playwright.sync_api import sync_playwright
        # Do not use browser by default: subresources/API calls need independent scope review.
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(user_agent=AGENT,accept_downloads=False)
            def handle(route):
                try:
                    if in_scope(route.request.url,seed,approved) and route.request.method=='GET' and self.allowed(route.request.url):
                        self.throttle(route.request.url); route.continue_(); return
                except Exception: pass
                route.abort()
            page.route('**/*',handle)
            page.goto(u,wait_until='domcontentloaded',timeout=45000); page.wait_for_timeout(2000); html=page.content(); browser.close(); return html
    def save(self,e,u,source,r,first,iterator):
        ct=r.headers.get('Content-Type','').lower(); cd=r.headers.get('Content-Disposition','')
        m=re.search(r"filename\*\s*=\s*UTF-8''([^;]+)|filename\s*=\s*\"?([^\";]+)",cd,re.I)
        name=safe_name(next((x for x in m.groups() if x), '') if m else Path(urlsplit(u).path.rstrip('/')).name)
        ispdf=first.lstrip().startswith(b'%PDF-')
        if ispdf and not name.lower().endswith('.pdf'): name=(Path(urlsplit(u).path).parent.name if name=='file' else name)+'.pdf'
        if 'pdf' in ct and not ispdf: raise RuntimeError('resposta declarada PDF sem assinatura PDF')
        if not ispdf and not (Path(name).suffix.lower() in EXT or 'attachment' in cd.lower() or looks_file(u)): raise RuntimeError('formato não reconhecido: '+ct)
        folder=self.out/'01-Originais'/e; folder.mkdir(parents=True,exist_ok=True)
        tmp=folder/(hashlib.sha256(u.encode()).hexdigest()+'.part'); digest=hashlib.sha256(); total=0
        try:
            with tmp.open('wb') as f:
                for chunk in __import__('itertools').chain([first],iterator):
                    total+=len(chunk)
                    if total>512*1024*1024: raise RuntimeError('arquivo excede limite de 512 MiB')
                    f.write(chunk); digest.update(chunk)
            sha=digest.hexdigest(); path=folder/(sha+'_'+name)
            existing=self.db.execute('SELECT original FROM documents WHERE entity=? AND sha256=?',(e,sha)).fetchone()
            if existing and Path(existing[0]).exists(): tmp.unlink(); path=Path(existing[0])
            else: tmp.replace(path)
        finally: tmp.unlink(missing_ok=True)
        pdf=''; quality='pendente de conversao'
        if ispdf:
            with fitz.open(path) as doc:
                if doc.needs_pass or not len(doc): raise RuntimeError('PDF protegido ou vazio; original preservado')
                missing=sum(not page.get_text().strip() for page in doc)
                quality=f'OCR pendente: {missing}/{len(doc)} paginas sem texto' if missing else 'texto presente em todas as paginas'
            dest=self.out/'02-PDFs-Para-IA'/e/path.name; dest.parent.mkdir(parents=True,exist_ok=True)
            if not dest.exists(): shutil.copy2(path,dest)
            pdf=str(dest)
        self.db.execute('INSERT OR REPLACE INTO documents VALUES(?,?,?,?,?,?,?)',(e,u,source,sha,str(path),pdf,quality))
    def run(self,e,seed,scan=False,pdf_only=False):
        approved=self.approved.get(e,[]); self.add(e,seed,'seed')
        for u in approved: self.add(e,u,'approved')
        self.db.commit(); n=0
        while not self.max_pages or n<self.max_pages:
            row=self.db.execute("SELECT url,source FROM queue WHERE entity=? AND status='pending' ORDER BY rowid LIMIT 1",(e,)).fetchone()
            if not row: break
            u,source=row; n+=1; status='done'; detail=''
            self.db.execute("UPDATE queue SET status='running' WHERE entity=? AND url=?",(e,u)); self.db.commit()
            print(e,n,u,flush=True)
            try:
                if scan and looks_file(u): status='candidate'
                else:
                    with self.fetch(u,e,seed,approved)[0] as r:
                        final=r.url; it=r.iter_content(65536); first=next(it,b''); ct=r.headers.get('Content-Type','').lower()
                        is_pdf=first.lstrip().startswith(b'%PDF-')
                        html=not is_pdf and ('text/html' in ct or first.lstrip().lower().startswith((b'<!doctype html',b'<html')))
                        if html:
                            if looks_file(u): raise RuntimeError('link de arquivo retornou HTML')
                            data=bytearray(first)
                            for chunk in it:
                                data.extend(chunk)
                                if len(data)>20*1024*1024: raise RuntimeError('HTML excede limite')
                            self.links(e,final,bytes(data),seed,approved)
                            if urlsplit(u).fragment.startswith('/'):
                                self.observe(e,u,'SPA requer validação de rotas e APIs')
                                if self.browser: self.links(e,u,self.render(u,seed,approved),seed,approved)
                        elif scan: status='candidate'
                        elif pdf_only and not is_pdf and 'pdf' not in ct:
                            status='skipped_non_pdf'; detail='Ignorado no modo somente PDFs'
                        else: self.save(e,u,source,r,first,it)
            except Exception as ex: status='failed'; detail=str(ex); print('FALHA:',detail,flush=True)
            self.db.execute('UPDATE queue SET status=?,detail=? WHERE entity=? AND url=?',(status,detail,e,u)); self.db.commit()
        self.report()
    def report(self):
        folder=self.out/'03-Relatorios'; folder.mkdir(exist_ok=True)
        for table in ('queue','external','documents','observations'):
            cur=self.db.execute('SELECT * FROM '+table)
            with (folder/(table+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
                w=csv.writer(f,delimiter=';'); w.writerow([x[0] for x in cur.description]); w.writerows([(chr(39)+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v) for v in row] for row in cur)
        print('Relatórios:',folder,flush=True)

def main():
    p=argparse.ArgumentParser(); p.add_argument('mode',choices=['scan','download','retry','report']); p.add_argument('--out',default='Acervo-Consorcios'); p.add_argument('--entity',default='all'); p.add_argument('--max-pages',type=int,default=0); p.add_argument('--delay',type=float,default=1.5); p.add_argument('--browser',action='store_true')
    p.add_argument('--pdf-only',action='store_true',help='Baixa somente PDFs e continua navegando pelas páginas')
    a=p.parse_args()
    c=Collector(a.out,a.delay,a.browser,a.max_pages)
    if a.mode=='report': c.report(); return
    selected=[(e,u) for e,u in seeds() if a.entity=='all' or e==a.entity or e.startswith(a.entity+'/')]
    if not selected: p.error('entidade desconhecida')
    for e,u in selected:
        if a.mode!='scan': c.db.execute("UPDATE queue SET status='pending' WHERE entity=? AND status='candidate'",(e,))
        if a.mode!='scan' and not a.pdf_only:
            c.db.execute("UPDATE queue SET status='pending' WHERE entity=? AND status='skipped_non_pdf'",(e,))
        if a.mode=='retry': c.db.execute("UPDATE queue SET status='pending' WHERE entity=? AND status='failed'",(e,))
        c.db.commit(); c.run(e,u,a.mode=='scan',pdf_only=a.pdf_only)
if __name__=='__main__': main()
