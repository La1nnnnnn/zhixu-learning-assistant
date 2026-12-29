# 知序 · 浏览器备用入口

本目录包含学习助手的业务代码和独立浏览器入口。使用 Windows 桌面版请在源码根目录运行 `setup-desktop.ps1`，无需运行本目录的浏览器安装脚本。

## 首次使用浏览器

需要 64 位 Windows、Python 3.12 x64 和联网下载依赖、模型。在包含 `setup.ps1` 的 app 目录打开 PowerShell，运行

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

完成后双击 `start.bat`，默认浏览器打开 http://127.0.0.1:5000/ 。关闭网页后服务仍会运行，退出请用 `stop.bat`。多次启动会检查本机服务身份。

导入 [示例课程](examples/demo-course.md)，选中资料并点击「仅检索原文」。本地解析、OCR、检索、重排、笔记、统计与周报无需 API Key。问答、出题、简答评分使用用户配置的模型服务，发送相关输入时可能产生费用。交卷与联网评分分开确认。详见 [API 说明](docs/api-compatibility.md)。

## 配置和数据

浏览器齿轮保存的密钥以明文写入本目录的 `.env`。系统环境变量优先，受其控制的字段无法从页面修改。请勿分享配置文件。桌面启动会跳过它，使用当前 Windows 账号保护的独立配置。

浏览器默认资料和模型在 `data/` 和 `data/models/`，与桌面资料分开。停服后再使用 `backup.bat` 和 `restore.bat`，操作前阅读脚本提示。请勿将浏览器库指向正在使用的桌面库。

## 开发

在本目录执行 `python -m unittest discover -s tests -v`。单测使用合成资料及服务替身。早期网页版本的测试范围见 [验证记录](docs/verification.md)。桌面源码 Beta 的安装与限制见随包根目录 README。

[AGPL-3.0-only](LICENSE) · [版权](COPYRIGHT.md) · [第三方组件](THIRD_PARTY_NOTICES.md) · [源码范围](SOURCE_AVAILABILITY.md)
