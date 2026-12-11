"""Small EXE manager. The application uses the separately bundled interpreter."""
import argparse,ctypes,hashlib,json,os,socket,subprocess,sys,threading,time,webbrowser
from http.client import HTTPConnection
from pathlib import Path

ROOT=Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent
FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)

def run_child(*args,**kwargs):
    # External bundled CPython must use its own DLLs, not the frozen manager's.
    frozen=os.name=='nt' and getattr(sys,'frozen',False)
    if frozen:ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:return subprocess.run(*args,**kwargs)
    finally:
        if frozen:ctypes.windll.kernel32.SetDllDirectoryW(str(sys._MEIPASS))

class Portable:
    def __init__(self,root=ROOT):
        self.root=Path(root).resolve();self.app=self.root/'app';self.python=self.root/'_runtime'/'python.exe'
        self.environment=os.environ.copy()
        for key in ['PYTHONHOME','PYTHONPATH']:self.environment.pop(key,None)
        system=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32'
        self.environment['PATH']=os.pathsep.join([str(system),str(system/'WindowsPowerShell/v1.0'),self.environment.get('PATH','')])
        self.environment.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',ANONYMIZED_TELEMETRY='False',PYTHONNOUSERSITE='1')
        if not self.python.is_file():raise RuntimeError('运行文件不完整，请将整个压缩包解压后再打开知序.exe。')
        self.info=json.loads(self.run_python('portable_bridge.py').stdout)
        self.port=int(self.info['port'])
        self.session=self.root/'portable-session.json'
        try:
            saved=json.loads(self.session.read_text(encoding='utf-8'))
            if saved.get('instance_id')==self.info['instance_id'] and type(saved.get('port')) is int and 1<=saved['port']<=65535:self.port=saved['port']
        except (OSError,ValueError):pass
    @property
    def url(self):return f'http://127.0.0.1:{self.port}'
    def run_python(self,script,*args,timeout=120):
        result=run_child([str(self.python),str(self.app/script),*map(str,args)],cwd=self.app,env=self.environment,
          stdin=subprocess.DEVNULL,capture_output=True,text=True,encoding='utf-8',errors='replace',creationflags=FLAGS,timeout=timeout)
        if result.returncode:raise RuntimeError((result.stderr or result.stdout or '本地操作失败，请查看日志。').strip()[-3000:])
        return result
    def health(self,port=None):
        connection=None
        try:
            connection=HTTPConnection('127.0.0.1',port or self.port,timeout=1)
            connection.request('GET','/api/health');response=connection.getresponse()
            if response.status!=200:return None
            value=json.load(response)
            return value if isinstance(value,dict) else None
        except Exception:return None
        finally:
            if connection:connection.close()
    def own_health(self):
        value=self.health()
        return value if value and value.get('application')=='zhixu' and value.get('instance_id')==self.info['instance_id'] else None
    def select_port(self):
        candidates=list(dict.fromkeys([self.port,*range(int(self.info['port']),min(int(self.info['port'])+30,65536))]))
        for port in candidates:
            status=self.health(port)
            if status and status.get('application')=='zhixu' and status.get('instance_id')==self.info['instance_id']:
                self.port=port;return
            try:
                with socket.socket() as candidate:candidate.bind(('127.0.0.1',port))
            except OSError:continue
            self.port=port;return
        raise RuntimeError('本机端口暂不可用，请关闭占用程序后重试。')
    def start(self,open_browser=True):
        self.select_port();self.environment['FLASK_PORT']=str(self.port)
        self.run_python('launch.py','--no-browser')
        state=self.own_health()
        if not state or not state.get('model_ready'):raise RuntimeError('启动状态未确认，请查看本地日志。')
        temp=self.session.with_name(self.session.name+'.tmp')
        temp.write_text(json.dumps({'port':self.port,'instance_id':self.info['instance_id']}),encoding='utf-8');os.replace(temp,self.session)
        if open_browser:webbrowser.open(self.url)
        return {'running':True,'url':self.url,'instance_id':self.info['instance_id'],'model_ready':state['model_ready']}
    def stop(self):
        shell=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
        result=run_child([str(shell),'-NoProfile','-ExecutionPolicy','Bypass','-File',str(self.app/'stop.ps1'),
             '-PythonPath',str(self.python),'-NonInteractive'],cwd=self.app,env=self.environment,stdin=subprocess.DEVNULL,
             capture_output=True,text=True,encoding='utf-8',errors='replace',creationflags=FLAGS,timeout=45)
        if result.returncode:raise RuntimeError((result.stdout or result.stderr or '停止失败').strip())
        if self.own_health():raise RuntimeError('服务仍在停止，请稍后重试。')
        return {'running':False}
    def backup(self,destination):
        if self.own_health():raise RuntimeError('请先停止本便携版服务，再备份资料。')
        return json.loads(self.run_python('data_backup.py','backup','--data',self.info['data'],'--output',destination,timeout=900).stdout)
    def restore(self,archive,destination):
        return json.loads(self.run_python('data_backup.py','restore','--archive',archive,'--destination',destination,timeout=900).stdout)

def gui(portable,no_browser=False):
    import tkinter as tk
    from tkinter import ttk,filedialog,messagebox
    kernel=ctypes.WinDLL('kernel32',use_last_error=True) if os.name=='nt' else None
    if kernel:
        from ctypes import wintypes
        kernel.CreateMutexW.argtypes=[wintypes.LPVOID,wintypes.BOOL,wintypes.LPCWSTR]
        kernel.CreateMutexW.restype=wintypes.HANDLE
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    mutex=kernel.CreateMutexW(None,False,'Local\\ZhixuPortable-'+portable.info['instance_id']) if kernel else None
    if mutex and ctypes.get_last_error()==183:
        if portable.own_health():webbrowser.open(portable.url)
        else:ctypes.windll.user32.MessageBoxW(None,'知序启动器已打开，请稍候。','知序',0x40)
        return
    window=tk.Tk();window.title('知序 · 本地学习助手');window.geometry('480x360');window.resizable(False,False)
    paper='#fffcef';ink='#2d2544';purple='#765297';window.configure(bg=paper)
    frame=tk.Frame(window,bg=paper,padx=28,pady=22);frame.pack(fill='both',expand=True)
    tk.Label(frame,text='✦ 知序',font=('Microsoft YaHei',23,'bold'),bg=paper,fg=ink).pack(anchor='w')
    tk.Label(frame,text='你的知识基地，安放在自己的电脑里。',bg=paper,fg='#79658a',font=('Microsoft YaHei',10)).pack(anchor='w',pady=(5,14))
    status=tk.StringVar(value='正在准备学习空间…');address=tk.StringVar(value='')
    tk.Label(frame,textvariable=status,bg='#eee5f3',fg=ink,anchor='w',padx=12,pady=9,font=('Microsoft YaHei',10)).pack(fill='x')
    tk.Label(frame,textvariable=address,bg=paper,fg='#79658a',font=('Consolas',10)).pack(anchor='w',pady=7)
    buttons=tk.Frame(frame,bg=paper);buttons.pack(fill='x');controls=[];busy=False
    def set_busy(value):
        nonlocal busy
        busy=value
        for button in controls:button.configure(state='disabled' if value else 'normal')
    def refresh_state():
        running=bool(portable.own_health());status.set('学习空间已就绪' if running else '服务已停止 · 资料仍保存在本机');address.set(portable.url if running else '')
    def work(action,done=None):
        if busy:return
        set_busy(True);status.set('正在处理，请稍候…')
        def finish(error,result):
            set_busy(False);refresh_state()
            if error:messagebox.showerror('知序',error,parent=window)
            elif done:done(result)
        def target():
            try:result=action();error=None
            except Exception as failure:result=None;error=str(failure)
            window.after(0,lambda:finish(error,result))
        threading.Thread(target=target,daemon=True).start()
    def add(text,command,row,column,primary=False):
        button=tk.Button(buttons,text=text,command=command,bg=purple if primary else '#efe4c8',fg='white' if primary else ink,
             relief='solid',bd=1,font=('Microsoft YaHei',10),padx=8,pady=7,width=17)
        button.grid(row=row,column=column,padx=(0,12),pady=6,sticky='ew');controls.append(button)
    def open_page():work(lambda:portable.start(open_browser=True))
    def backup():
        if portable.own_health() and not messagebox.askokcancel('备份资料','备份前需要停止本便携版服务。是否停止并继续？',parent=window):return
        filename=filedialog.asksaveasfilename(parent=window,title='保存学习备份',defaultextension='.zip',filetypes=[('学习备份','*.zip')],initialfile='知序-学习备份-'+time.strftime('%Y%m%d-%H%M%S')+'.zip')
        if filename:
            def action():portable.stop();return portable.backup(filename)
            work(action,lambda result:messagebox.showinfo('备份完成','学习备份已保存。\n'+result['archive'],parent=window))
    def restore():
        archive=filedialog.askopenfilename(parent=window,title='选择学习备份',filetypes=[('学习备份','*.zip')])
        if not archive:return
        parent=filedialog.askdirectory(parent=window,title='选择恢复位置（将在其中创建新目录）')
        if parent:
            destination=Path(parent)/('知序-恢复数据-'+time.strftime('%Y%m%d-%H%M%S'))
            work(lambda:portable.restore(archive,str(destination)),lambda result:messagebox.showinfo('恢复完成','数据已恢复到新目录，原数据保留。\n'+result['data']+'\n使用这份数据的步骤见便携版说明。',parent=window))
    add('打开学习页面',open_page,0,0,True);add('停止服务',lambda:work(portable.stop),0,1)
    add('备份学习资料',backup,1,0);add('恢复备份',restore,1,1)
    tk.Label(frame,text='API设置在网页右上角的小齿轮中。',bg=paper,fg='#79658a',font=('Microsoft YaHei',9)).pack(anchor='w',pady=(12,0))
    def close():
        if busy:messagebox.showinfo('知序','当前操作尚未完成，请稍候。',parent=window);return
        if portable.own_health():
            if not messagebox.askokcancel('退出知序','退出启动器将停止本便携版服务，学习资料会保留。',parent=window):return
            work(portable.stop,lambda _:window.destroy())
        else:window.destroy()
    window.protocol('WM_DELETE_WINDOW',close)
    window.after(120,lambda:work(lambda:portable.start(open_browser=not no_browser)))
    window.mainloop()
    if mutex:kernel.CloseHandle(mutex)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--action',choices=['start','stop','info','backup','restore']);parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--output');parser.add_argument('--archive');parser.add_argument('--destination');parser.add_argument('--result')
    args=parser.parse_args()
    try:
        portable=Portable()
        if not args.action:gui(portable,args.no_browser);return 0
        if args.action=='info':result=portable.info
        elif args.action=='start':result=portable.start(open_browser=not args.no_browser)
        elif args.action=='stop':result=portable.stop()
        elif args.action=='backup':result=portable.backup(args.output)
        else:result=portable.restore(args.archive,args.destination)
        value={'ok':True,'result':result};code=0
    except Exception as error:
        value={'ok':False,'error':str(error)};code=1
        if not args.action:
            ctypes.windll.user32.MessageBoxW(None,str(error),'知序无法启动',0x10)
    if args.result:Path(args.result).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    if sys.stdout:print(json.dumps(value,ensure_ascii=True))
    return code
if __name__=='__main__':raise SystemExit(main())
