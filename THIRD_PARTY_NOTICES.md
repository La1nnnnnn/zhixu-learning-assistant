# 知序 Windows 免安装体验版 1 · 第三方声明

知序原创代码采用 [AGPL-3.0-only](LICENSE)。各第三方组件保留各自的版权与条款。以下路径以免安装版 program/ 为基准。软件按现状提供，不附担保。

- [组件清单](notices/packages.json) 按安装位置列出 101 项后端依赖和 8 项桌面依赖，合并重复版本后共 108 项。每项包含版本、许可摘要、原文路径和 PyPI 来源。部分软件含多重或传递许可，完整条款以包内原文为准。
- [配套源码与构建说明](notices/BUILD.md) 和 [原始地址及 SHA-256](notices/sources.json) 随包提供。应用内“许可与源码”提供本版本应用源码。配套的 Zhixu-portable-beta1-third-party-source.zip 提供同一份应用源码和 8 份独立上游归档，可在取得程序包的同一发布位置免费获取。
- 免安装版包含 CPython、Python 依赖、Windows 桌面组件和两组本地模型。系统 WebView2 Runtime、Windows OCR 语言包、开发工具链均不随包提供。

## Windows 组件

- Microsoft WebView2 SDK 1.0.3856.49 的 5 个 DLL 来自 pywebview 6.2.1，逐个匹配[官方 NuGet](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3856.49)。完整保留 [Microsoft LICENSE](notices/SDK-LICENSE.txt) 和 [NOTICE](notices/SDK-NOTICE.txt)。保留绑定查找所需的三个架构目录，程序仅面向 Windows x64。
- pywebview 使用 BSD-3-Clause，pythonnet、clr_loader 和 bottle 使用 MIT，其他依赖见清单。Windows 版排除了 Android JAR 和旧版 WebBrowserInterop DLL。
- proxy_tools 0.1.0 的 PyPI 元数据写 MIT，实际代码头标注 BSD 并沿用 Werkzeug 的署名。保留 Armin Ronacher 和 Jonathan Tushman 的版权声明、原代码头及[上游 BSD 文本](notices/proxy-license.txt)。[上游文件](https://github.com/jtushman/proxy_tools/blob/db43f1e35d4f90a65c5a4d56d9e9af88212ec6e6/LICENSE.txt)的措辞与占位符原样保留。未将其简化为单一 MIT 授权。
- CPython 3.12.10 x64 来自[官方嵌入包](https://www.python.org/downloads/release/python-31210/)，保留 [_runtime/LICENSE.txt](_runtime/LICENSE.txt)。仅调整 python312._pth 的本地模块查找路径。

## 文档、模型及图表

- PyMuPDF 2.2、MuPDF 1.28.6、Layout 和 4LLM 按 AGPL 路线使用。原文分别见 [PyMuPDF](notices/PyMuPDF-COPYING.txt)、[MuPDF](notices/MuPDF-COPYING.txt)、[Layout](notices/layout-LICENSE.txt) 与 [4LLM](notices/4llm-LICENSE.txt)。certifi、tqdm 与 orjson 中涉及 MPL-2.0 的源文件随配套源码附件提供，其余适用许可继续有效。
- 附带 BAAI 的 [BGE Small 中文](https://huggingface.co/BAAI/bge-small-zh-v1.5) 与 [BGE Reranker](https://huggingface.co/BAAI/bge-reranker-base) 的 Xenova ONNX 导出和分词器。原模型卡标明 MIT。导出版本未单列新的许可字段。[原模型卡与转换说明](app/licenses/portable/BGE-model-licenses-and-sources.md)、[MIT 原文](app/licenses/portable/FlagEmbedding-MIT-LICENSE.txt) 和 models 下的版本清单共同记录来源。
- ONNX Runtime 的 [LICENSE](app/runtime/onnxruntime/LICENSE) 和 [第三方声明](app/runtime/onnxruntime/ThirdPartyNotices.txt) 已保留。Apache ECharts 6.0.0、d3 和其余应用依赖见[应用说明](app/THIRD_PARTY_NOTICES.md)。
