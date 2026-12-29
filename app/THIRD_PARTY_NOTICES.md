# 第三方说明

## PyMuPDF：选择AGPL开源路线

PyMuPDF/MuPDF及整合的4LLM/Layout代码版权归Artifex和相关贡献者，以所用版本保留的上游声明为准。本项目未修改这些上游库，不声称拥有其版权。

PDF解析使用PyMuPDF；安装包元数据和[上游许可说明](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright)列明AGPL与商业双许可。本项目按AGPL开源方向发布源码，保留PDF解析器；不以原MIT草案覆盖PyMuPDF条款。项目顶层AGPL全文见[LICENSE](LICENSE)，上游声明副本见[PyMuPDF-COPYING.txt](licenses/PyMuPDF-COPYING.txt)。本仓库仅发布Beta源码，免安装二进制的完整对应源码及分发安排仍须另验收；详见[Artifex许可说明](https://artifex.com/licensing)和[源码提供说明](SOURCE_AVAILABILITY.md)。

## Apache ECharts 6.0.0

前端本地包含`frontend/echarts.min.js`，保留原始许可头。其许可和版权不由本项目许可证替代。

- 上游：[Apache ECharts 6.0.0](https://github.com/apache/echarts/tree/6.0.0)
- [上游许可副本](licenses/echarts-LICENSE.txt)
- [上游NOTICE副本](licenses/echarts-NOTICE.txt)
- [上游所列d3子组件许可](licenses/LICENSE-d3.txt)

本项目源码不分发Python依赖安装包或Embedding/Reranker模型权重；使用安装脚本下载这些组件时，应遵守相应上游条款。


## Python依赖信息

[锁定依赖声明清单](docs/third-party-dependencies.json)记录101项依赖的已安装版本、声明和许可文件哈希。这是来源清单，不是对所有未来分发组合的法律认证。本源码包没有捆绑这些依赖的安装包。

PyMuPDF 2.2整合了4LLM/Layout代码；[pymupdf4llm 2.2](https://pypi.org/project/pymupdf4llm/2.2/)与[pymupdf-layout 2.2](https://pypi.org/project/pymupdf-layout/2.2/)是其上游说明的空兼容包，不将缺少许可字段误判成单独收费插件。


## 便携候选的来源与组装

见[可核对的输入清单](docs/portable-materials.json)和[组装步骤](docs/portable-build.md)。源码仓库不内嵌第三方大型源代码归档；实际便携候选另有对应源码目录及许可文件。材料已取得不等于所有附加二进制来源问题均已关闭。
