# 知序 · 个人学习助手

**Windows 桌面源码 Beta**　|　中文界面　|　单人本机使用　|　[AGPL-3.0-only](LICENSE)

把课件放进知序，先查原文，再带着依据提问、做题、复盘。你可以打开引用核对上下文，标记暂时无法核实的内容，或把思考写进笔记。每周可以在本地生成学习周报。

**第一次体验无需 API Key。** 导入、OCR、检索、重排、阅读、笔记和周报均在本机完成。需要在线问答或出题时，再配置自己的模型服务。

## 在 Windows 上运行

准备 64 位 Windows、带 pip 的 [Python 3.12 x64](https://www.python.org/downloads/release/python-31210/) 和 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。构建使用 Windows PowerShell 及 .NET Framework 4.x 的编译器。图片识别需要 Windows 对应的 OCR 语言包。

1. 下载并完整解压源码到自己可写的文件夹。在包含 `setup-desktop.ps1` 的目录打开 PowerShell。
2. 首次安装运行下列命令。需要联网访问 Python 官网、PyPI 和 Hugging Face，模型文件合计约 373 MiB。请等待出现 `Desktop setup complete`。
3. 双击同一目录下生成的 **知序.exe**。以后直接双击即可。可以为它创建桌面快捷方式，请保留旁边的目录。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup-desktop.ps1
```

找不到 Python 时，在命令末尾加 `-PythonPath "C:\Python312\python.exe"`，换成实际安装位置。脚本会校验嵌入式 Python 和两个本地模型，安装锁定版本的依赖并生成图标。源码包不含已安装的程序或模型，免安装版尚未发布。

## 用一份示例开始

1. 从冒险地图选择添加资料，导入 [示例课程](app/examples/demo-course.md)。也支持 PDF、PPTX、DOCX、Markdown、TXT、PNG 和 JPG。
2. 在探索营地选中这份资料，输入「青禾项目本轮依据覆盖率是多少」，点击 **仅检索原文**。展开右侧引用，核对数字的含义和适用范围。检索相似度不代表答案一定正确。
3. 需要 AI 解释时，从右上角齿轮打开 **API 设置**，填写你自己的 Key，核对服务商、地址和模型。保存不会发起测试请求。你还可以选择多份资料、生成测验，交卷后按需确认联网评分。

## 哪些内容会离开电脑

| 操作 | 数据与费用 |
| --- | --- |
| 仅检索、读原文、记笔记、看统计、生成周报 | 本地处理，不使用模型 API 额度 |
| 在线提问 | 可能发送问题、相关对话、选中的资料片段、文件名与定位信息。发送范围以界面为准 |
| 出题、简答评分 | 按任务发送必要的资料片段、题目或作答。请在确认前核对 |
| 费用提醒 | 默认每次提示。提问可选「下次启动再通知」或「不再通知」，可从输入框下方恢复。换接收方或模型后重新确认 |

关闭提醒后，点击提问或按 Enter 会发送请求。**模型服务商可能向该 Key 对应的账户收费，超时也可能产生费用。** 关闭提醒不会取消计费。请勿将无权外发的资料交给在线服务。模型兼容性和输出质量需自行核对，详见 [API 说明](app/docs/api-compatibility.md)。

## 桌面与浏览器

两种入口保留各自的资料、对话和模型设置。切换入口时看不到另一边的资料是正常现象。无需删除或改名浏览器配置。

| | Windows 桌面 | [备用浏览器入口](app/README.md) |
| --- | --- | --- |
| 启动 | 根目录的知序.exe | 在 app 下单独安装后双击 start.bat |
| 本机端口 | 18756 | 默认 5000 |
| 资料与记录 | `lab/desktop_preview/` | 默认 `app/data/` |
| API 设置 | `desktop/private/api.bin`，当前 Windows 账号加密 | `app/.env`，本机明文，可由系统环境变量覆盖 |
| 退出 | 关闭主窗口，等待后台退出 | 运行 app/stop.bat |

程序目录里含个人资料。升级前完全退出，单独备份学习目录。不要整目录上传、将桌面加密配置复制给他人，或把真实材料附在 Issue 中。浏览器备份工具只用于浏览器库。当前不会自动导入旧版库。

## 常见问题

- **下载中断**　检查网络是否可访问上面的下载站点，再运行安装命令。校验失败时保留原目录，尝试在新解压的源码目录安装，不要覆盖已有学习库。
- **窗口未打开**　确认 WebView2 已安装、程序目录可写、18756 端口可用。查看 `desktop/window.log` 和 `lab/desktop_preview/service.log`。反馈前删除个人路径和资料内容。
- **重复启动**　再次双击会尝试唤起已有窗口。上次关闭时若仍有任务，请等其退出后再试。
- **API 无法使用**　检查服务地址、模型名和额度。保存成功只表示配置写入本机。在线服务暂不可用时，仍可使用仅检索原文。

## 开发和反馈

前端采用 HTML、CSS、JavaScript 和 ECharts。桌面窗口使用 pywebview 与 WebView2，后端使用 Flask、SQLite、ChromaDB 和本地 ONNX 模型。业务逻辑在 `app/`，窗口和启动器在 `desktop/`。

安装后在根目录运行下列检查。单测和配置检查使用合成资料，无需付费 API。

```powershell
py -3.12 -m unittest discover -s app/tests -v
py -3.12 -I -B desktop/check_profiles.py
py -3.12 -I -B tools/export_source.py
```

最后一条命令按明确的文件清单生成 `releases/source-<摘要>/`，包含独立源码目录与 ZIP。相同内容已导出时不会覆盖。更新代码后请重新生成匹配的源码。提交反馈时请说明系统版本、入口、复现步骤和预期结果，并使用虚构资料。

[版权说明](COPYRIGHT.md) · [第三方组件](THIRD_PARTY_NOTICES.md) · [源码范围](app/SOURCE_AVAILABILITY.md) · [已知限制](app/KNOWN_ISSUES.md)
