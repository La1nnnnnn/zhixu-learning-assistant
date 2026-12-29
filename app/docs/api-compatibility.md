# API兼容边界

默认配置为DeepSeek；API设置允许更换Key、服务地址和模型。更换这三项不会改变本地Embedding、ChromaDB或Reranker。

程序向`API地址 + /chat/completions`发送HTTP请求，使用`Authorization: Bearer ...`，读取`choices[0].message.content`。

| 功能 | 需要的服务能力 |
|---|---|
| 问答 | system/user/assistant消息、temperature、max_tokens及文本content |
| 出题、简答评分 | 上述能力，以及`response_format: {"type":"json_object"}`和符合提示词约定的JSON |
| 仅检索、解析、索引、统计与周报 | 不调用外部生成服务 |

模型名、参数限制、上下文长度、结构化输出以及返回格式可能因服务商而异。非兼容协议需要适配代码；设置保存成功仅表示配置已写入，不代表接口已通过验证。

远程地址要求HTTPS；本机地址允许HTTP。当前调用层要求非空Key字段，本地无鉴权服务也需要根据其兼容方式配置。不要把自己的Key写入源码或提交到Git。

新配置默认使用 deepseek-flash。已有配置保留原模型名。桌面源码版使用本机模拟服务验证，真实模型的可用性与计费请以对应服务商为准。
