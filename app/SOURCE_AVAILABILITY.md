# 应用源码与分发范围

本候选提供原创应用的Python/HTML/CSS/JavaScript/SVG、四类系统提示词、安装/启动/停止脚本、公开测试及依赖版本锁。浏览器应用文件清单见 [SOURCE_MANIFEST.json](SOURCE_MANIFEST.json)。桌面版另按 [DESKTOP_FILES](prepare_source_offer.py) 固定清单提供桌面 C# 启动器、图标生成脚本、安装脚本、桌面代码和测试。桌面源码包根目录包含 app、desktop 和 tools。网页页脚的“许可与源码”可读取许可证并下载与当前应用匹配的源码包。

下载由明确文件清单生成，排除`.env`、`data/`、`runtime/`、模型权重、真实课件和学习记录。源码可从本目录、随包源码ZIP或运行后的本机下载入口取得；如另有官方仓库地址，以实际发布记录为准，不依赖猜测的链接。

## 第三方组件

本源码包没有捆绑Python解释器、依赖安装包或模型权重；ECharts按其原许可与NOTICE保留。依赖版本与声明信息见[依赖清单](docs/third-party-dependencies.json)，安装脚本和锁文件用于重建应用运行环境。

PyMuPDF 2.2整合了先前的4LLM/Layout代码；同版本`pymupdf4llm`与`pymupdf-layout`是上游说明的兼容占位包。它们的元数据缺少独立许可字段，不据此推断其另需付费。PyMuPDF本身的开源AGPL路线与版权声明按上游要求保留。

## 二进制、免安装包与网络服务

当前准备的是源码候选，**未批准发布旧r3便携ZIP，也未声称免安装二进制的全部对应源码安排已验收**。历史构建资料见[旧版源码说明](docs/portable-source.md)。以后分发二进制时，还需核对其实际版本、构建脚本、第三方对应源码和许可材料，确保接收者能按适用条款取得对应源码。不能仅用一个不完整或过期的链接代替此项。

若修改版本供他人通过网络交互使用，应根据AGPL第13节提供该版本所需的对应源码获取机会；当前下载入口提供应用部分与依赖来源资料，不能据此把任意未来组合服务的全部义务视为已完成。[AGPL全文](LICENSE)、[PyMuPDF上游说明](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright)。
