"""意图模块配置包

包含意图定义配置文件，用于意图识别模块。
"""

import os

# 默认意图定义文件路径
DEFAULT_INTENT_DEFINITIONS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "intent_definitions.json"
)

__all__ = ["DEFAULT_INTENT_DEFINITIONS_PATH"]
