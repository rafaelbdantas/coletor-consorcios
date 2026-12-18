import sys, os, threading, queue, subprocess, csv, json
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import crawler, prepare

def main():
    if len(sys.argv)>1 and sys.argv[1] in ('--worker','--prepare'):
        mode=sys.argv.pop(1)
        # A interface decodifica a saída do processo filho como UTF-8.
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.reconfigure(encoding='utf-8', errors='backslashreplace')
        if mode=='--worker': crawler.main()
        else: prepare.main()
        return
    root=tk.Tk(); root.title('Coletor de Consórcios — versão piloto'); root.geometry('850x620')
    frame=ttk.Frame(root,padding=18); frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='Coletor de documentos públicos',font=('Segoe UI',18,'bold')).pack(anchor='w')
    ttk.Label(frame,text='42 endereços cadastrados • piloto: cobertura dos portais ainda não validada').pack(anchor='w',pady=8)
    dest=tk.StringVar(value=str(Path.home()/'Documents'/'Acervo-Consorcios'))
    line=ttk.Frame(frame); line.pack(fill='x'); ttk.Entry(line,textvariable=dest).pack(side='left',fill='x',expand=True)
    ttk.Button(line,text='Escolher pasta',command=lambda: choose()).pack(side='left')
    def choose():
        p=filedialog.askdirectory();
        if p: dest.set(p)
    entity=tk.StringVar(value='ceara/cisvale'); ttk.Label(frame,text='Consórcio ou estado').pack(anchor='w',pady=(12,0))
    ttk.Combobox(frame,textvariable=entity,values=['all','ceara','bahia']+[e for e,u in crawler.seeds()],state='readonly').pack(fill='x')
    browser=tk.BooleanVar(value=False); ttk.Checkbutton(frame,text='Usar Microsoft Edge para SPA (experimental)',variable=browser).pack(anchor='w')
    pdf_only=tk.BooleanVar(value=True); ttk.Checkbutton(frame,text='Baixar somente PDFs',variable=pdf_only).pack(anchor='w')
    limit=tk.StringVar(value='0'); line=ttk.Frame(frame); line.pack(fill='x'); ttk.Label(line,text='Limite de páginas por consórcio (0 = sem limite): ').pack(side='left'); ttk.Entry(line,textvariable=limit,width=8).pack(side='left')
    status=tk.StringVar(value='Pronto para teste.'); ttk.Label(frame,textvariable=status).pack(anchor='w',pady=8)
    buttons=ttk.Frame(frame); buttons.pack(fill='x'); log=tk.Text(frame,height=16,wrap='word'); log.pack(fill='both',expand=True,pady=10)
    events=queue.Queue(); proc=None
    def start(mode):
        nonlocal proc
        if proc is not None: return
        try:
            n=int(limit.get()); assert n>=0; out=Path(dest.get()).expanduser().resolve(); out.mkdir(parents=True,exist_ok=True)
        except Exception: messagebox.showerror('Erro','Informe uma pasta válida e limite inteiro não negativo.'); return
        base=[sys.executable] if getattr(sys,'frozen',False) else [sys.executable,str(Path(__file__).resolve())]
        args=['--prepare','--out',str(out)] if mode=='prepare' else ['--worker',mode,'--out',str(out),'--entity',entity.get(),'--max-pages',str(n)]+(['--browser'] if browser.get() else [])
        if mode in ('download','retry') and pdf_only.get():
            args.append('--pdf-only')
        env=dict(os.environ,PYTHONIOENCODING='utf-8',PYTHONUNBUFFERED='1')
        try: proc=subprocess.Popen(base+args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except Exception as exc: messagebox.showerror('Erro',str(exc)); return
        status.set('Executando: '+mode); p=proc
        def reader():
            for s in p.stdout: events.put(('log',s))
            events.put(('done',p.wait()))
        threading.Thread(target=reader,daemon=True).start()
    def stop():
        if proc is not None: proc.terminate(); status.set('Interrompendo…')
    def tick():
        nonlocal proc
        try:
            while True:
                kind,value=events.get_nowait()
                if kind=='log': log.insert('end',value); log.see('end')
                else: proc=None; status.set('Execução encerrada (código %s). Consulte relatórios; não implica cobertura completa.'%value)
        except queue.Empty: pass
        root.after(150,tick)
    def open_folder():
        p=Path(dest.get()); p.mkdir(parents=True,exist_ok=True); os.startfile(str(p))
    def sources():
        if proc is not None: return
        path=Path(dest.get())/'03-Relatorios'/'external.csv'
        if not path.exists(): messagebox.showinfo('Fontes','Execute uma coleta ou mapeamento primeiro.'); return
        win=tk.Toplevel(root); win.title('Autorizar fontes externas relacionadas'); win.geometry('900x400')
        ttk.Label(win,text='Selecione somente URLs comprovadamente relacionadas à entidade. A autorização inclui o caminho e parâmetros indicados.').pack()
        rows=list(csv.DictReader(path.open(encoding='utf-8-sig'),delimiter=';')); listing=tk.Listbox(win,selectmode='extended'); listing.pack(fill='both',expand=True)
        for r in rows: listing.insert('end',r['entity']+' | '+r['url'])
        def approve():
            conf=Path(dest.get())/'approved_sources.json'; data=json.loads(conf.read_text()) if conf.exists() else {}
            for i in listing.curselection():
                r=rows[i]; u=r['url']; values=data.setdefault(r['entity'],[])
                if u not in values: values.append(u)
            conf.write_text(json.dumps(data,indent=2),encoding='utf-8'); win.destroy(); messagebox.showinfo('Fontes','Autorizações salvas. Execute a coleta novamente.')
        ttk.Button(win,text='Autorizar selecionadas',command=approve).pack()
    for name,cmd in [('Mapear',lambda:start('scan')),('Coletar / retomar',lambda:start('download')),('Reprocessar falhas',lambda:start('retry')),('Preparar PDFs',lambda:start('prepare')),('Parar',stop),('Abrir pasta',open_folder),('Fontes externas',sources)]: ttk.Button(buttons,text=name,command=cmd).pack(side='left',padx=2)
    def close():
        if proc is not None:
            if not messagebox.askyesno('Sair','Interromper coleta?'): return
            stop()
        root.destroy()
    root.protocol('WM_DELETE_WINDOW',close); root.after(150,tick); root.mainloop()
if __name__=='__main__': main()
