# 知序 · 本地个人学习助手（Beta）

用自己的资料学习、提问、测评和复盘。面向AI产品经理学习场景，采用像素主题HTML SPA。

这是可继续迭代的Beta源码。主要流程已有实现与有限样本验证，不承诺任意资料都能完整解析、检索或回答正确。当前面向Windows单人本机使用。

本项目以AGPL-3.0-only发布Beta源码，保留当前PDF功能。本仓库只发布源码，免安装包另行验收后再提供；已验证范围及已知限制见下文和[第三方说明](THIRD_PARTY_NOTICES.md)。

## 能做什么

- 拖拽上传PDF、PPTX、DOCX、MD、TXT及PNG/JPG，后台自动解析、必要时本地OCR并建立索引。
- 按单份或全部可用资料进行RAG问答，查看来源正文；支持近期同范围多轮对话和历史管理。
- 生成单选、判断和1道简单选做简答；提交后自动判分并展示成绩。
- 自动记录提问和测评活动，以有效测评计算知识点掌握度，用雷达图和环形图展示。
- 保存个人笔记，点击后生成Markdown学习周报。

技术栈：Flask、SQLite、ChromaDB、本地BGE Embedding与INT8 Reranker、DeepSeek API、原生HTML/CSS/JS和本地ECharts。

## 本地与联网的边界

资料保存、解析、OCR、向量化、检索、重排序和学习记录在本地。AI问答、出题、简答评分以及有学习数据的周报会把相应输入发送到配置的模型服务；这些功能需要联网和自己的API额度。

没有API Key也可以上传、建立索引和“仅检索原文”。首次安装依赖和模型需要联网下载，准备完成后检索模型在本地运行。

Embedding和Reranker按已验证的固定版本准备，并校验模型文件大小及SHA-256。安装脚本不会自动追随模型仓库的最新版本；已有验证通过的模型清单保持不变。

## Windows源码首次运行

需要64位Windows、Python 3.12和可写的程序目录。系统自带的Windows OCR需要相应语言包；复杂图片仍有识别限制。

已在现有Windows主机用独立Python、空依赖和模型目录完成首装及42项通路检查；全新Windows系统仍待复验，详见[验证记录](docs/verification.md)。

在解压或克隆后的项目目录打开PowerShell：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

如果未自动找到Python，可指定路径：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 -PythonPath "C:\Python312\python.exe"
```

安装会把依赖放到`runtime/`、模型放到`data/models/`。准备完成后双击`start.bat`，或运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1
```

默认打开`http://127.0.0.1:5000/`。关闭网页不会停止后台服务；停止请使用`stop.bat`。重复启动会检查程序和数据实例，避免串用其他副本。

源码压缩包不包含EXE、Python运行时、模型或用户数据。它与免安装包是不同交付物；本仓库不附旧版本的便携ZIP。

## 配置模型API

网页右上角齿轮 → API设置：填写自己的API Key。高级设置可修改API地址及模型名称；地址填到`/v1`等前缀，不包含`/chat/completions`。

默认DeepSeek。其他服务须兼容Chat Completions请求、Bearer认证及程序需要的JSON结构化输出；并非所有API或所有模型都能直接使用。其他服务商尚未逐一实测，详见[API兼容边界](docs/api-compatibility.md)。

设置写在本机`.env`，页面不回显已有密钥。换服务地址时需要确认；保存配置不会自动发出计费请求。

## 开始体验

先上传仓库自带的[虚构演示资料](examples/demo-course.md)，尝试：

- 青禾项目本轮依据覆盖率是多少？这个数能代表所有问题的回答准确率吗？
- 向量检索与重排序分别做什么？
- 青禾项目负责人叫什么名字？资料没有提供时助手应说明缺口。

然后生成一份5题测评。提问次数只代表活跃度，知识点掌握度由有效评分计算；选做简答留空不扣分。

## 开发与验证

只安装依赖而不下载模型，可运行：

```powershell
python -m pip install --target runtime -r requirements-lock.txt
python -m unittest discover -s tests -v
```

公开单元测试使用合成资料与模型替身，不读取真实学习库，也不调用付费API。真实模型和私有课程的验证范围见[验证记录与限制](docs/verification.md)。

目录说明见[工作流](docs/architecture.md)，已知限制见[KNOWN_ISSUES.md](KNOWN_ISSUES.md)。

## 数据与备份

用户资料、向量索引和学习记录位于`data/`；本机配置在`.env`。这些目录和文件已被Git忽略，仍请在提交前检查暂存清单。

停服后可使用`backup.bat`和`restore.bat`，先阅读脚本帮助和提示。不要把真实课程、答卷、对话或带密钥的配置作为公开问题附件。

## 许可

本项目原创应用代码按[AGPL-3.0-only](LICENSE)发行，版权与范围见[COPYRIGHT.md](COPYRIGHT.md)。第三方组件保留各自许可，见[第三方说明](THIRD_PARTY_NOTICES.md)。

页脚“许可与源码”可阅读完整许可证、下载匹配的应用源码；具体范围见[源码提供说明](SOURCE_AVAILABILITY.md)。API Key、课件和学习记录不公开。本源码包不含模型权重、Python运行时或依赖安装包，尚未批准分发旧r3或新的免安装EXE。
