"""shmem UDMA 通信实现。"""

from .backend import (BW_COLUMNS, LAT_COLUMNS, LAT_VARIANTS, SUPPORTED_OPS,
                      UdmaBackend)

__all__ = ["BW_COLUMNS", "LAT_COLUMNS", "LAT_VARIANTS", "SUPPORTED_OPS",
           "UdmaBackend"]
