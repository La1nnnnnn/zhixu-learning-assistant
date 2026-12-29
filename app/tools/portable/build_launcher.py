"""Reproducible launcher build using project-only build tools and Tcl data."""
import os,shutil,sys
from pathlib import Path
PROJECT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(PROJECT/'build-tools/pyinstaller'))
source=Path(sys.base_prefix)/'tcl'
target=PROJECT/'build-tools/tcl'
if source.is_dir() and not target.exists():shutil.copytree(source,target)
if target.is_dir():
    os.environ['TCL_LIBRARY']=str(target/'tcl8.6');os.environ['TK_LIBRARY']=str(target/'tk8.6')
from PyInstaller.__main__ import run
run(['--noconfirm','--onefile','--windowed','--name','知序',
     '--distpath',str(PROJECT/'build-tools/portable-exe/dist'),
     '--workpath',str(PROJECT/'build-tools/portable-exe/work'),
     '--specpath',str(PROJECT/'build-tools/portable-exe'),str(Path(__file__).with_name('launcher.py'))])
