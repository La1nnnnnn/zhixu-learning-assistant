# 知序 Windows x64 免安装体验版 1 · 源码和重建说明

程序附件为 Zhixu-Windows-x64-portable-beta1.zip。配套源码附件为 Zhixu-portable-beta1-third-party-source.zip。两者应在同一发布位置同时免费提供，可分别下载。普通运行只需程序包。核对附件时用 Get-FileHash -Algorithm SHA256 与同名 .sha256 文件对比。

## 附件内容

- 源码附件根目录的 zhixu-application-source.zip 与程序包 program/app/frontend/source.zip 完全相同。包含知序的 Python、HTML、JS、C#、图标生成、版本锁、测试、脚本和声明。主程序使用 AGPL-3.0-only，见应用源码 LICENSE。
- sources/ 下保留上游原始归档。每个文件的版本来源和 SHA-256 在 notices/sources.json 中。可从列出的固定 URL 下载并按清单命名。所有来源的条款分别适用。完整依赖版本、上游发行页和许可原文的位置见 notices/packages.json，路径相对于免安装包的 program/。
- PyMuPDF 2.2、MuPDF 1.28.6、Layout 和 4LLM 为 PDF 组件的四组源码。后两份使用 Python 安装包内 _build.py 所示的 Git 提交。certifi、tqdm 和 orjson 的对应源码按 MPL 相关声明保留，适用范围及其他许可见各包文件。proxy_tools 的 0.1.0 源码归档与上游 BSD 文本一起提供。

## 重建 Windows 程序

1. 准备 Windows x64、Python 3.12 x64（含 pip）、Windows PowerShell、.NET Framework 4.x 编译器与 WebView2 Runtime。完整解压配套源码附件，再将其中的 zhixu-application-source.zip 解压到独立目录。
2. 在包含 setup-desktop.ps1 的应用源码根目录打开 PowerShell。先准备锁定的依赖和本地模型，再构建免安装版。示例中 D:\sources 指向解压后的源码附件根目录。输出目录应为空。
   
       powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup-desktop.ps1
       py -3.12 -I -B tools\build_portable.py --inputs . --source-inputs "D:\sources\sources" --output "dist\Zhixu-Windows-x64-portable-beta1.zip"

3. 使用 dist 中的程序与配套源码附件。构建器逐项检查依赖、许可、模型、SDK 和源码。桌面安装脚本使用 PyPI 版本锁，首次运行需联网。构建器不读取个人配置与资料。

## PDF 组件源码定位

知序使用上游发布的 Windows wheel。以下供检查或自行重新编译上游组件，未宣称逐字节复现 wheel。各组件保持上游原始文件。

- PyMuPDF 2.2 的 setup.py 说明了依赖和环境参数。相应构建记录使用 SWIG 4.5.1。准备适用的 Visual Studio C++ 工具链、Python 开发环境和 SWIG。解压 PyMuPDF、MuPDF、Layout 和 4LLM 四份源码。
- 在 PyMuPDF 上游源码目录内，将 PYMUPDF_SETUP_MUPDF_BUILD 指向解压后的 MuPDF 根目录，PYMUPDF_SETUP_PATH_LAYOUT 指向含 source/layout 和 source/tgif 的目录，PYMUPDF_SETUP_PATH_4LLM 指向含 src/__init__.py 的 4LLM 源码根目录。按上游 setup.py 和 pyproject.toml 执行 python -m pip wheel . --no-deps。保留 Layout 和 4LLM 的 LICENSE 文件。PyPI 同版本两个空兼容包不含这些构建输入。
- 其他组件以 notices/packages.json 中对应版本的发行页和上游构建说明为准。编译 orjson 还需要 Rust 及其 pyproject.toml 指定的构建后端。此附件未打包 Windows SDK、系统工具链或 Microsoft Edge 浏览器运行时。
