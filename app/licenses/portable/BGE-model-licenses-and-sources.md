# BGE模型许可与固定来源

本候选包含两个本地ONNX模型，不只包含Embedding。模型文件与分词器SHA见各模型目录manifest.json；本次没有改变模型权重、清单或推理设置。

## bge-small-zh-v1.5

- 导出仓库：Xenova/bge-small-zh-v1.5，固定revision `75c43b069aac4d136ba6bc1122f995fedcfd2781`。
- 原模型：BAAI/bge-small-zh-v1.5，核对模型卡的revision `7999e1d3359715c523056ef9478215996d62a620`，声明MIT。
- 该导出模型README与原模型README已随licenses目录保留；原模型仓库没有独立LICENSE文件，不能编造为已下载。

## bge-reranker-base

- 导出仓库：Xenova/bge-reranker-base，固定revision `280bcc27a84e0b898c251e06fddb25171bd9b101`。
- 原模型：BAAI/bge-reranker-base，核对模型卡的revision `2cfc18c9415c912f9d8155881c133215df768a70`，声明MIT。
- 该导出模型README与原模型README已随licenses目录保留；原模型仓库没有独立LICENSE文件，不能编造为已下载。

全文MIT许可保留在bge-license.txt及FlagEmbedding-MIT-LICENSE.txt；后者取自FlagOpen/FlagEmbedding的固定提交 `897baa67c0ffddbfccf4e6776ff55310d67809d4`：
https://raw.githubusercontent.com/FlagOpen/FlagEmbedding/897baa67c0ffddbfccf4e6776ff55310d67809d4/LICENSE

该文本与原包bge-license.txt忽略换行后是否一致：True。
模型卡的许可证声明与转换README是来源证据；基础模型核对revision不冒充原始ONNX转换时的训练或底模revision。
