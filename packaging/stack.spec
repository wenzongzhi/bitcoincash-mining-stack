import sys
from pathlib import Path
import tomllib
from PyInstaller.utils.hooks import collect_submodules

root = Path(SPECPATH).parent
src = root / 'src/bch_mining_stack'
version = tomllib.loads((root/'pyproject.toml').read_text('utf8'))['project']['version']
numbers = tuple(map(int,version.split('.'))) + (0,)
windows = {}
if sys.platform == 'win32':
    from PyInstaller.utils.win32.versioninfo import VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct, VarFileInfo, VarStruct
    windows['version'] = VSVersionInfo(ffi=FixedFileInfo(filevers=numbers,prodvers=numbers),
        kids=[StringFileInfo([StringTable('040904B0', [
            StringStruct('ProductName','BCH Mining Stack'),StringStruct('ProductVersion',version),
            StringStruct('FileVersion',version)])]),VarFileInfo([VarStruct('Translation',[1033,1200])])])
a=Analysis([str(src/'__main__.py')], pathex=[str(root/'src'),str(root/'.work/core')],
    datas=[(str(src/f), 'bch_mining_stack/'+f) for f in ['sql','static']]+[(str(root/'pyproject.toml'),'.'),(str(root/'vendor/core.lock'),'.')],
    hiddenimports=collect_submodules('uvicorn')+['_cffi_backend','_argon2_cffi_bindings._ffi'])
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='bch-mining-stack',console=True,upx=False,**windows)
coll=COLLECT(exe,a.binaries,a.datas,name='bch-mining-stack',upx=False)
