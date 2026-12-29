# Windows 桌面源码版第三方组件

原应用的 PyMuPDF、ECharts、后端依赖与许可材料见 [应用第三方说明](app/THIRD_PARTY_NOTICES.md)、[依赖清单](app/docs/third-party-dependencies.json) 和 [许可证目录](app/licenses/)。原创代码沿用 [AGPL-3.0-only](LICENSE)。

## 桌面依赖

下表根据当前 [版本锁](desktop/requirements.txt) 和安装包的许可声明整理。包内的 LICENSE、NOTICE 及嵌入组件的单独条款继续适用。

| PyPI 包 | 版本 | 包许可声明 |
| --- | --- | --- |
| pywebview | 6.2.1 | BSD-3-Clause |
| pythonnet | 3.2.1 | MIT |
| clr_loader | 0.3.1 | MIT |
| cffi | 2.1.1 | MIT-0 |
| pycparser | 3.12 | BSD-3-Clause |
| proxy_tools | 0.1.0 | MIT |
| bottle | 0.13.5 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |

安装脚本从 Python 官网获取 [CPython 3.12.10 Windows 嵌入版](https://www.python.org/downloads/release/python-31210/)，保留其 LICENSE.txt。桌面窗口需要 [WebView2 Runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)。本源码包不打包 Python、WebView2、.NET 或已安装的 PyPI 组件。

## 本地模型

安装时下载 [Xenova/bge-small-zh-v1.5](https://huggingface.co/Xenova/bge-small-zh-v1.5) 和 [Xenova/bge-reranker-base](https://huggingface.co/Xenova/bge-reranker-base) 的固定版本文件。来源、提交号和校验值见 [向量模型脚本](app/prepare_model.py) 与 [重排脚本](app/prepare_reranker.py)。源码包不含模型权重。

本说明覆盖源码 Beta。制作免安装包前需按实际携带的组件重新核对分发条款、声明、模型许可和对应源码。
