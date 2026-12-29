# 历史 Windows 便携包组装与来源

> 本文仅保留旧版 PyInstaller 构建记录。当前 Windows 桌面版请按源码根目录 README 运行 setup-desktop.ps1，使用 desktop/Launcher.cs 和 pywebview。

本脚本组装本地已准备的输入，不下载、不安装系统功能，也不自动批准发布。真实配置与学习资料不纳入包。

## 已核对的输入

- 服务解释器：官方CPython 3.12.10 x64 embedded ZIP，SHA-256 4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3。
- 现有启动器：冻结Python 3.12.16、Tcl/Tk 8.6.15，PyInstaller 6.22.3；启动器程序码与tools/portable/launcher.py核对一致。外部解释器与冻结解释器是不同输入。
- 应用依赖：requirements-lock.txt，当前101项；固定BGE Embedding与INT8 Reranker权重及SHA见各自manifest。
- 第三方材料：docs/portable-materials.json保留确切版本、原始公开URL、目标路径与SHA，不包含本机绝对路径。wheel安装包不能冒充对应源码。

## 准备与组装

先按README准备源码依赖与两个模型。重建启动器的环境要求及命令见portable-source.md；本轮复用经源码核对的既有EXE，没有声称逐字节重编成功。

下载官方embedded ZIP并核对上述SHA；按portable-materials.json取得相同材料。在自己的materials.local.json中增加每项source字段，填写已下载文件的本机路径。该本地JSON不提交Git。

```powershell
python tools/portable/build_portable.py --source-root . --python-zip inputs/python-3.12.10-embed-amd64.zip --dependencies runtime --models data/models --launcher inputs/知序.exe --launcher-sha256 b18a98c5d80f3e7e8f838fa67ccc9e981f2f6b4cedbd29fbc110d9feecf797ae --materials materials.local.json --output-folder output/知序-免安装版 --output-zip output/知序-Windows免安装候选.zip --version local-candidate --validate-only
```

移除--validate-only进行实际组装，使用全新的输出位置。脚本拒绝覆盖旧包、错误依赖/模型/运行时/材料哈希、包含私人路径的源码清单和非空Key示例。

包内build-inputs.json及文件清单保存实际输入和输出哈希，不保留本机输入绝对路径。应用完整源码可从app/frontend/source.zip获得；第三方源码归档在根目录“对应源码/”，各组件许可在licenses/以及runtime内保留。

## 范围

组装脚本和核心源码材料不代表已证明每个上游二进制均可逐字节重编。特别是PyMuPDF附加_features/_tgif/layout模块的来源覆盖仍须核对；未关闭这一项前不宣称便携二进制公开分发全部验收通过。完整Windows桌面首装验收与本机/单元CI分别记录。
