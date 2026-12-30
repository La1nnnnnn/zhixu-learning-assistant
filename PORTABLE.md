知序 · Windows 免安装体验版 1

首次使用
1. 把整个 ZIP 解压到可写的本地短路径，例如 D:\学习\知序。保留知序.exe 旁的 program 目录。
2. 双击知序.exe。无需安装 Python 或手动下载模型。若提示缺少 WebView2，请从微软安装 Evergreen Runtime 后重试。
   https://developer.microsoft.com/microsoft-edge/webview2/
3. 在冒险地图添加同目录的「示例资料.md」。等解析完成后到探索营地选择它，输入「向量检索和重排序分别做什么」，点「仅检索原文」并展开引用。
4. 退出时直接关闭窗口，等待保存完成。若提示端口 18758 被占用，请先检查是否有另一个免安装副本正在运行。

数据和隐私
• 导入、原文检索、笔记和周报在本机完成。图片识别需要 Windows 对应语言包。
• 在线问答、出题、简答评分需要在右上角配置自己的 API。服务商可能收到资料片段和问题并向该账户收费，关闭提醒仍可能计费。
• 个人文件保存在自动生成的 userdata 内。library 是资料和学习记录，private 是当前 Windows 账号保护的 API 配置，webview 是窗口缓存和本地偏好，temp 是临时目录。
• 完全退出后再备份。换电脑请只复制 library，在新电脑重新填写密钥。无法解密的旧配置会留在 private 目录并标为 unreadable。
• 本版不会自动继承旧版资料。请勿让两个版本共用资料目录。升级时请先完整保留旧目录，解压到新目录，按该版本说明复制兼容的资料副本，切勿直接覆盖原库。旧版本回退请使用原来的备份。
• 分享时请使用最初下载的 ZIP。请勿分享运行后的文件夹、日志或个人资料。
• 本包为本地体验版，未做代码签名。支持 Windows x64。首次打开较慢时请等候。遇到问题检查 userdata 下的 window.log 和 service.log。

源码和构建
原创程序按 AGPL-3.0-only 提供。见 program/LICENSE、program/THIRD_PARTY_NOTICES.md 和程序页脚「许可与源码」。本版应用源码包在 program/app/frontend/source.zip，含启动器和打包脚本。
配套附件 Zhixu-portable-beta1-third-party-source.zip 包含第三方源码，普通用户无需下载。该附件可从程序包的同一位置免费取得。详见 program/notices/BUILD.md 和 program/notices/packages.json。
