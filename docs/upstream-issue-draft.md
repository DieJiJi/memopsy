# 上游 Issue 草稿（手动粘贴到 LivingMemory 仓库）

地址：https://github.com/lxfight-s-Astrbot-Plugins/astrbot_plugin_livingmemory/issues/new

标题：[Feature] 希望提供记忆导出与软归档 API，供外部审计工具安全接入

正文：

你好，我是 LivingMemory 的用户，我的 QQ 陪聊机器人小鱼儿跑在 AstrBot + LivingMemory 上已经两个月了，感谢这个插件。

最近我做了一个开源的记忆审计工具 Memopsy（https://github.com/DieJiJi/memopsy），定位是给长期记忆库做离线只读体检：检测注入残片、近重复、极性冲突、过期日程、刷帖垃圾，并模拟召回劫持（我的机器人实测 20.4% 的召回槽位被污染记忆占据）。它通过适配器从外部解析 livingmemory.db 文件，不 import 插件代码（也避开 AGPL 传染问题），目前只读。

想和上游商量两个接口，让审计后的清理能走官方通道、保持索引一致，而不是让用户直改数据库：

1. **导出 API**：一条命令或 WebUI 按钮，导出 documents + memory_atoms 为 JSONL（含 metadata、importance、status、时间戳）。现在外部工具只能解析 SQLite 文件，schema 一变就碎。
2. **软归档 API**：按 id 列表把记忆置为 archived（可恢复），并同步更新 FAISS/FTS 索引。审计工具生成声明式修剪计划，用户复核后调用此 API 执行，带撤销。

如果方向认可，我愿意提 PR 实现（导出先行，软归档随后），也欢迎指正设计。Memopsy 的 DirtyMemory-Bench 和检测逻辑如果对插件自身的记忆卫生有参考价值，随意取用。

谢谢！
