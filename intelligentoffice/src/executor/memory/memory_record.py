"""
记忆记录类

"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Optional


@dataclass
class MemoryRecord:
    """记忆记录"""
    
    id: str
    content: str
    timestamp: datetime
    source: str
    metadata: Dict[str, str] = field(default_factory=dict)
    
    def get_formatted_timestamp(self) -> str:
        """获取格式化的时间戳"""
        return self.timestamp.strftime("%Y-%m-%d %H:%M:%S")
    
    def to_dict(self) -> Dict:
        """转为字典"""
        return {
            "id": self.id,
            "content": self.content,
            "timestamp": self.timestamp.isoformat(),
            "source": self.source,
            "metadata": self.metadata,
        }
    
    @classmethod
    def from_dict(cls, data: Dict) -> "MemoryRecord":
        """从字典创建"""
        timestamp = data.get("timestamp")
        if isinstance(timestamp, str):
            timestamp = datetime.fromisoformat(timestamp)
        elif timestamp is None:
            timestamp = datetime.now()
        
        return cls(
            id=data.get("id", ""),
            content=data.get("content", ""),
            timestamp=timestamp,
            source=data.get("source", ""),
            metadata=data.get("metadata", {}),
        )
