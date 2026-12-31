"""通信实现：每种通信方式一个目录。

第一阶段用一个**字典**做 backend 选择，不做插件发现或能力矩阵
（docs/PROJECT_DESIGN.md §4.4：不为未来功能提前设计框架）。
"""

from .base import Backend, BackendResult, TimingMeta
from .ubmem import UbmemBackend
from .udma import UdmaBackend
from .urma import UrmaBackend

#: backend 名 -> 类
BACKENDS = {
    "aiv_ubmem": UbmemBackend,
    "aiv_urma": UrmaBackend,
    "shmem_udma": UdmaBackend,
}


def build(name, options):
    """按名字与选项构造 backend；未知名字直接报错，不静默回退。"""
    if name not in BACKENDS:
        raise KeyError(f"unknown backend {name!r}; known: {', '.join(sorted(BACKENDS))}")
    return BACKENDS[name](**options)


__all__ = ["BACKENDS", "Backend", "BackendResult", "TimingMeta",
           "UbmemBackend", "UdmaBackend", "UrmaBackend", "build"]
