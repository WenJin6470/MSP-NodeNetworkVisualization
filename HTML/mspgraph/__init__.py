"""MSP 节点网可视化 —— 发现与聚合实现（v0.4 方案）。

模块划分：

- ``config``    配置加载与校验（agent / hub）
- ``sources``   数据源扫描（dir / peers / cmd）
- ``probe``     TCP 探活
- ``graph``     图构建、overlay 合并、自动边
- ``store``     hub 端快照存储与 TTL
- ``agent``     本机角色：扫描 + 本地页 + 定时上报
- ``hub``       服务器角色：接收上报 + 合并 + 全局页
- ``httpd``     HTTP 处理器（含 token 校验）
"""
from __future__ import annotations

__version__ = "0.4.0"
