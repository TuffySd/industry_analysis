"""
基于文件存储的长期记忆实现

不依赖数据库，使用本地 JSON 文件持久化用户记忆
"""
import json
import logging
import os
import uuid
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Dict, List, Optional

from .memory_record import MemoryRecord


logger = logging.getLogger(__name__)


class FileBasedLongTermMemory:
    """
    基于文件存储的长期记忆实现
    不依赖数据库，使用本地 JSON 文件持久化用户记忆
    """
    
    def __init__(self, user_id: str, agent_name: str, memory_dir: str = "./memory_data"):
        """
        初始化长期记忆
        
        Args:
            user_id: 用户 ID
            agent_name: Agent 名称
            memory_dir: 记忆存储目录
        """
        self._user_id = user_id
        self._agent_name = agent_name
        self._memory_dir = memory_dir
        self._user_memories: Dict[str, List[MemoryRecord]] = {}
        self._user_tags: Dict[str, Dict[str, str]] = {}
        self._lock = Lock()
        
        self._initialize_memory_directory()
        self._load_user_memory()
    
    @property
    def user_id(self) -> str:
        return self._user_id
    
    def _initialize_memory_directory(self) -> None:
        """初始化记忆存储目录"""
        try:
            dir_path = Path(self._memory_dir)
            if not dir_path.exists():
                dir_path.mkdir(parents=True, exist_ok=True)
                logger.info(f"Created memory directory: {self._memory_dir}")
        except Exception as e:
            logger.error(f"Failed to create memory directory: {e}")
    
    def _get_user_memory_file(self) -> Path:
        """获取用户记忆文件路径"""
        return Path(self._memory_dir) / f"user_{self._user_id}_memory.json"
    
    def _get_user_tags_file(self) -> Path:
        """获取用户标签文件路径"""
        return Path(self._memory_dir) / f"user_{self._user_id}_tags.json"
    
    def _load_user_memory(self) -> None:
        """加载用户记忆"""
        try:
            memory_file = self._get_user_memory_file()
            if memory_file.exists():
                with open(memory_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for user_id, records in data.items():
                        self._user_memories[user_id] = [
                            MemoryRecord.from_dict(r) for r in records
                        ]
                total_records = sum(len(records) for records in self._user_memories.values())
                logger.info(f"Loaded {total_records} memory records for user {self._user_id}")
            
            tags_file = self._get_user_tags_file()
            if tags_file.exists():
                with open(tags_file, "r", encoding="utf-8") as f:
                    self._user_tags = json.load(f)
                logger.info(f"Loaded {len(self._user_tags)} tags for user {self._user_id}")
                
        except Exception as e:
            logger.error(f"Failed to load user memory: {e}")
    
    def _save_user_memory(self) -> None:
        """保存用户记忆"""
        try:
            with self._lock:
                # 保存记忆
                memory_file = self._get_user_memory_file()
                memory_data = {
                    user_id: [r.to_dict() for r in records]
                    for user_id, records in self._user_memories.items()
                }
                with open(memory_file, "w", encoding="utf-8") as f:
                    json.dump(memory_data, f, ensure_ascii=False, indent=2)
                
                # 保存标签
                tags_file = self._get_user_tags_file()
                with open(tags_file, "w", encoding="utf-8") as f:
                    json.dump(self._user_tags, f, ensure_ascii=False, indent=2)
                    
        except Exception as e:
            logger.error(f"Failed to save user memory: {e}")
    
    def add(self, content: str, metadata: Optional[Dict[str, str]] = None) -> None:
        """
        存储记忆
        
        Args:
            content: 记忆内容
            metadata: 元数据
        """
        record = MemoryRecord(
            id=str(uuid.uuid4()),
            content=content,
            timestamp=datetime.now(),
            source=self._agent_name,
            metadata=metadata or {},
        )
        
        if self._user_id not in self._user_memories:
            self._user_memories[self._user_id] = []
        
        self._user_memories[self._user_id].append(record)
        self._save_user_memory()
        logger.debug(f"Added memory for user {self._user_id}: {content[:50]}...")
    
    def search(self, query: str, limit: int = 5) -> List[MemoryRecord]:
        """
        搜索记忆
        
        Args:
            query: 搜索关键词
            limit: 返回结果数量限制
            
        Returns:
            匹配的记忆记录列表
        """
        if self._user_id not in self._user_memories:
            return []
        
        records = self._user_memories[self._user_id]
        
        # 过滤匹配的记录
        if query:
            query_lower = query.lower()
            filtered = [
                r for r in records
                if self._matches_query(r, query_lower)
            ]
        else:
            filtered = records
        
        # 按时间倒序排列
        sorted_records = sorted(filtered, key=lambda r: r.timestamp, reverse=True)
        
        return sorted_records[:limit]
    
    def _matches_query(self, record: MemoryRecord, query: str) -> bool:
        """检查记录是否匹配查询"""
        if not query:
            return True
        
        # 检查内容
        if query in record.content.lower():
            return True
        
        # 检查元数据
        for value in record.metadata.values():
            if query in value.lower():
                return True
        
        return False
    
    def get_user_tags(self) -> Dict[str, str]:
        """获取用户标签"""
        return self._user_tags.get(self._user_id, {}).copy()
    
    def set_user_tag(self, key: str, value: str) -> None:
        """设置用户标签"""
        if self._user_id not in self._user_tags:
            self._user_tags[self._user_id] = {}
        
        self._user_tags[self._user_id][key] = value
        self._save_user_memory()
        logger.debug(f"Set tag {key}={value} for user {self._user_id}")
    
    def set_user_tags(self, tags: Dict[str, str]) -> None:
        """批量设置用户标签"""
        if self._user_id not in self._user_tags:
            self._user_tags[self._user_id] = {}
        
        self._user_tags[self._user_id].update(tags)
        self._save_user_memory()
        logger.debug(f"Set {len(tags)} tags for user {self._user_id}")
    
    def remove_user_tag(self, key: str) -> None:
        """删除用户标签"""
        if self._user_id in self._user_tags and key in self._user_tags[self._user_id]:
            del self._user_tags[self._user_id][key]
            self._save_user_memory()
    
    def get_all_memories(self) -> List[MemoryRecord]:
        """获取所有记忆"""
        return self._user_memories.get(self._user_id, [])
    
    def clear_user_memory(self) -> None:
        """清除用户记忆"""
        if self._user_id in self._user_memories:
            del self._user_memories[self._user_id]
        if self._user_id in self._user_tags:
            del self._user_tags[self._user_id]
        self._save_user_memory()
        logger.info(f"Cleared all memory for user {self._user_id}")
