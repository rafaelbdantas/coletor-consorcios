"""Optional offline PDF conversion and OCR; originals are never altered."""
import argparse, sqlite3, shutil, subprocess, tempfile, os
from pathlib import Path
import fitz
from crawler import Collector

def convert(original, dest, office):
    ext=original.suffix.lower()
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        if ext in {'.png','.jpg','.jpeg','.tif','.tiff'}:
            with fitz.open(original) as image:
                dest.write_bytes(image.convert_to_pdf())
        elif ext in {'.doc','.docx','.xls','.xlsx','.csv','.odt','.ods','.rtf','.txt','.ppt','.pptx'}:
            if not office: raise RuntimeError('LibreOffice não encontrado; instale ou informe --office')
            subprocess.run([office,'-env:UserInstallation='+ (tmp/'profile').as_uri(),'--headless','--convert-to','pdf','--outdir',str(tmp),str(original.resolve())],check=True,timeout=180,capture_output=True)
            generated=tmp/(original.stem+'.pdf')
            if not generated.exists(): raise RuntimeError('LibreOffice não gerou PDF')
            shutil.copy2(generated,dest)
        else: raise RuntimeError('Formato não suportado nesta versão')

def main():
    p=argparse.ArgumentParser(); p.add_argument('--out',default='Acervo-Consorcios'); p.add_argument('--office',default=shutil.which('soffice') or (r'C:\Program Files\LibreOffice\program\soffice.exe' if Path(r'C:\Program Files\LibreOffice\program\soffice.exe').exists() else '')); p.add_argument('--ocr',action='store_true'); a=p.parse_args()
    c=Collector(a.out); rows=c.db.execute('SELECT entity,url,original,pdf,quality FROM documents').fetchall()
    for e,u,orig,pdf,q in rows:
        original=Path(orig)
        is_pdf=original.suffix.lower()=='.pdf'
        folder=c.out/'02-PDFs-Para-IA'/e
        dest=Path(pdf) if pdf else folder/(original.name if is_pdf else original.name+'.pdf')
        tmp=dest.with_suffix('.part.pdf')
        try:
            if not dest.exists() or (not pdf and not is_pdf):
                dest.parent.mkdir(parents=True,exist_ok=True)
                if is_pdf:
                    shutil.copy2(original,tmp)
                else:
                    convert(original,tmp,a.office)
                with fitz.open(tmp) as d:
                    if not len(d): raise RuntimeError('PDF vazio')
                tmp.replace(dest)
            with fitz.open(dest) as d: missing=sum(not x.get_text().strip() for x in d); total=len(d)
            q=f'OCR pendente: {missing}/{total}' if missing else 'texto presente em todas as paginas'
            if missing and a.ocr:
                exe=shutil.which('ocrmypdf')
                if not exe: raise RuntimeError('OCRmyPDF não encontrado; instalar separadamente')
                subprocess.run([exe,'--skip-text','-l','por',str(dest),str(tmp)],check=True,timeout=1800,capture_output=True)
                with fitz.open(tmp) as d:
                    if len(d)!=total: raise RuntimeError('OCR mudou número de páginas')
                    missing=sum(not x.get_text().strip() for x in d)
                tmp.replace(dest); q=f'OCR executado; {missing}/{total} paginas sem texto'
            c.db.execute('UPDATE documents SET pdf=?,quality=? WHERE entity=? AND url=?',(str(dest),q,e,u))
        except Exception as ex:
            c.db.execute('UPDATE documents SET pdf=?,quality=? WHERE entity=? AND url=?',(str(dest) if dest.exists() else '',str(ex),e,u))
        finally: tmp.unlink(missing_ok=True); c.db.commit()
    c.report()
if __name__=='__main__': main()
