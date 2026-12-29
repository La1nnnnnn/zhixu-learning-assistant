# 历史免安装版启动器源码与构建资料

> 下文描述旧版。桌面源码 Beta 使用根目录下的 desktop/Launcher.cs、desktop/build.ps1 和 desktop/bootstrap.py，尚未提供免安装包。

`tools/portable/launcher.py`和`build_launcher.py`来自当前项目的实际启动器源码；本轮未修改启动器逻辑。应用本身的源码在项目根目录及backend/frontend中。免安装版是“启动器EXE + 外部Python + 同一套应用代码”的文件夹，不是只有一个EXE。

## 重新构建启动器

需要Windows x64、带Tcl/Tk的完整Python 3.12与可写目录。此处不能仅用没有Tk的精简Python替代。

```powershell
python -m pip install --target build-tools/pyinstaller -r tools/portable/requirements-build.txt
python tools/portable/build_launcher.py
```

输出位于build-tools/portable-exe/dist/。这些命令提供构建资料，本轮未重新执行EXE构建，也不声称生成了与旧EXE逐字节相同的二进制。

## 尚未批准二进制公开分发

旧r3便携ZIP已落后，不作为当前源码的同版本附件。以后制作新包时需按当前应用源码、匹配的启动器、锁定依赖及模型重新组装并验证；同时保留Python、PyInstaller、PyMuPDF、模型及其他第三方声明。

AGPL二进制分发的对应源码义务不限于给出本应用的Python文件；还须根据实际捆绑组件提供适用的源代码获取安排和构建材料。当前仅准备源码候选，没有据此批准新旧EXE/便携ZIP公开分发。
