"""MSP 节点网 —— PyQt6 桌面容器。

把仓库里的 ``HTML/`` 实现（原生 HTML/CSS/Canvas + 标准库 HTTP 服务）装进
一个 Qt 窗口里：Python 侧负责启动后端、承载 WebEngine、维护窗口状态；
网页仍然完全来自 ``HTML/web/``，不复制、不改写，HTML 更新后重新启动即可。
"""

__version__ = "0.1.0"
__all__ = ["__version__"]
