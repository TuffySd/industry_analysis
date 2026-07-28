import os
import sys

import platform
if platform.system() == 'Darwin' and platform.machine() == 'arm64':
    os.environ['OMP_NUM_THREADS'] = '1'
    os.environ['MKL_NUM_THREADS'] = '1'

import json
import faiss
import pickle
import threading
import numpy as np
from typing import Any, Dict, Optional, List
import requests

from src.tools.tools.base_tool import Tool
from src.app.config import settings


class EntityRecognitionTool(Tool):
    """实体识别工具 - 整合 entity-recognition 核心功能
    
    功能：
    - 错别字纠正：基于拼音和词频的中文纠错
    - LLM实体抽取：调用大语言模型进行实体识别
    - 实体归一化：基于FAISS向量检索的语义相似度匹配
    """

    _instance = None
    _lock = threading.Lock()
    _model = None
    _initialized = False
    _model_loaded = False
    _execute_lock = threading.Lock()

    def __init__(self):
        super().__init__(
            name="entity_recognition",
            description="金融实体识别工具，识别用户问题中的股票、板块、期货、指数等实体，支持错别字纠正和实体归一化"
        )

        self._index = None
        self._ids = None
        self._names = None
        self._symbols_type = []
        self._stcode_type = []
        self._symbols_stcode = []
        self._stcode_name = []
        self._symbols_name = []
        self._raw_json_data = {}

    @classmethod
    def get_instance(cls):
        """获取单例实例"""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def _get_skill_base_path(self) -> str:
        """获取 skill 目录的基础路径"""
        backend_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
        return os.path.join(backend_dir, "src", "intent", "rewriter", "entity-recognition")

    def initialize(self) -> None:
        """轻量初始化 - 不加载模型，首次使用时才加载"""
        if self._initialized:
            return

        try:
            skill_base_path = self._get_skill_base_path()
            index_path = os.path.join(skill_base_path, "src", "faiss_lib", "faiss_index")
            raw_json_path = os.path.join(skill_base_path, "src", "data", "named_datasets.json")

            self._index = faiss.read_index(os.path.join(index_path, "sename_index.faiss"))

            with open(os.path.join(index_path, "sename_ids.pkl"), "rb") as f:
                self._ids = pickle.load(f)
            with open(os.path.join(index_path, "sename_names.pkl"), "rb") as f:
                self._names = pickle.load(f)

            with open(raw_json_path, 'r', encoding='utf-8') as f:
                self._raw_json_data = json.load(f)

            for top_key in self._raw_json_data:
                for k, v in self._raw_json_data[top_key].items():
                    pass

            self._initialized = True
            print("✓ Entity recognition tool initialized (lightweight mode)")
        except Exception as e:
            print(f"⚠️ Entity recognition tool initialization failed: {e}")
            self._initialized = True

    def _lazy_initialize(self) -> None:
        """延迟加载模型和向量搜索实例 - 首次使用时调用"""
        if self._model_loaded:
            return

        with self._lock:
            if self._model_loaded:
                return

            try:
                skill_base_path = self._get_skill_base_path()

                src_path = os.path.join(skill_base_path, "src")
                if src_path not in sys.path:
                    sys.path.insert(0, src_path)
                sys.path.insert(0, os.path.join(skill_base_path, "src", "faiss_lib"))
                sys.path.insert(0, os.path.join(skill_base_path, "src", "api"))

                import types
                src_module = types.ModuleType('src')
                src_module.config = types.ModuleType('src.config')

                class DummyLogger:
                    def info(self, *args, **kwargs): pass
                    def error(self, *args, **kwargs): pass
                    def warning(self, *args, **kwargs): pass

                src_module.config.logger = DummyLogger()
                sys.modules['src'] = src_module
                sys.modules['src.config'] = src_module.config

                from sentence_transformers import SentenceTransformer
                from semantic_similarity_retrieval import search_vector_class
                model_path = os.path.join(skill_base_path, "m3e-small")

                if EntityRecognitionTool._model is None:
                    print("🔄 Loading SentenceTransformer model (m3e-small) on demand...")
                    EntityRecognitionTool._model = SentenceTransformer(model_path, device="cpu")
                    print("✓ SentenceTransformer model loaded")

                self._model = EntityRecognitionTool._model

                if not hasattr(self, '_search_vector_instance') or self._search_vector_instance is None:
                    print("🔄 Loading search_vector_class on demand...")
                    self._search_vector_instance = search_vector_class()
                    print("✓ search_vector_class loaded")

                self._model_loaded = True
                print("✓ Entity recognition model loaded successfully")
            except Exception as e:
                print(f"⚠️ Lazy initialization failed: {e}")
                self._model_loaded = False

    def download_metadata(self) -> Dict[str, Any]:
        """从 OSS 下载最新元数据"""
        skill_base_path = self._get_skill_base_path()
        raw_json_path = os.path.join(skill_base_path, "src", "data", "named_datasets.json")
        
        oss_url = getattr(settings, 'LLM_WORDRECOGNITION_OSS_URL', None)
        if not oss_url:
            return {"code": 1, "msg": "OSS URL 未配置", "data": None}

        try:
            response = requests.get(oss_url, timeout=30)
            response.raise_for_status()
            
            with open(raw_json_path, "wb") as f:
                f.write(response.content)
            
            print(f"✓ 元数据已从 OSS 下载并覆盖到 {raw_json_path}")
            return {"code": 0, "msg": "元数据下载成功", "data": raw_json_path}
        except Exception as e:
            print(f"元数据下载失败: {e}")
            return {"code": 1, "msg": f"元数据下载失败: {str(e)}", "data": None}

    def rebuild_faiss_index(self) -> Dict[str, Any]:
        """重新构建 FAISS 索引"""
        skill_base_path = self._get_skill_base_path()
        raw_json_path = os.path.join(skill_base_path, "src", "data", "named_datasets.json")
        index_path = os.path.join(skill_base_path, "src", "faiss_lib", "faiss_index")
        model_path = os.path.join(skill_base_path, "m3e-small")

        try:
            with open(raw_json_path, 'r', encoding='utf-8') as f:
                data = json.load(f)

            names, codes = [], []
            for top_key in data:
                for k, v in data[top_key].items():
                    names.append(v["sename"])
                    codes.append(v.get("stcode", v.get("symbol", "")))
                    for alias in v.get("extra", {}).get("bm", []):
                        names.append(alias)
                        codes.append(v.get("stcode", ""))
                    for alias in v.get("extra", {}).get("cym", []):
                        names.append(alias)
                        codes.append(v.get("stcode", ""))

            if not hasattr(self, '_model') or self._model is None:
                from sentence_transformers import SentenceTransformer
                self._model = SentenceTransformer(model_path, device="cpu")

            vectors = self._model.encode(names, normalize_embeddings=True)
            dim = vectors.shape[1]
            index = faiss.IndexFlatIP(dim)
            index.add(np.asarray(vectors.astype('float32')))

            faiss.write_index(index, os.path.join(index_path, "sename_index.faiss"))
            with open(os.path.join(index_path, "sename_ids.pkl"), "wb") as f:
                pickle.dump(codes, f)
            with open(os.path.join(index_path, "sename_names.pkl"), "wb") as f:
                pickle.dump(names, f)

            self._reload_index_data()

            print(f"✓ FAISS 索引重建成功，共 {len(names)} 条数据")
            return {"code": 0, "msg": "FAISS 索引重建成功", "data": {"count": len(names)}}
        except Exception as e:
            print(f"FAISS 索引重建失败: {e}")
            return {"code": 1, "msg": f"FAISS 索引重建失败: {str(e)}", "data": None}

    def _reload_index_data(self) -> None:
        """重新加载索引数据到内存"""
        skill_base_path = self._get_skill_base_path()
        index_path = os.path.join(skill_base_path, "src", "faiss_lib", "faiss_index")
        raw_json_path = os.path.join(skill_base_path, "src", "data", "named_datasets.json")

        self._index = faiss.read_index(os.path.join(index_path, "sename_index.faiss"))
        
        with open(os.path.join(index_path, "sename_ids.pkl"), "rb") as f:
            self._ids = pickle.load(f)
        with open(os.path.join(index_path, "sename_names.pkl"), "rb") as f:
            self._names = pickle.load(f)

        with open(raw_json_path, 'r', encoding='utf-8') as f:
            self._raw_json_data = json.load(f)

        self._symbols_name = []
        self._symbols_type = []
        self._stcode_type = []
        self._symbols_stcode = []
        self._stcode_name = []

        for top_key in self._raw_json_data:
            for k, v in self._raw_json_data[top_key].items():
                self._symbols_name.append({v["symbol"]: v["sename"]})
                self._symbols_type.append({v["symbol"]: top_key})
                self._stcode_type.append({v["stcode"]: top_key})
                self._symbols_stcode.append({v["symbol"]: v["stcode"]})
                self._stcode_name.append({v["stcode"]: v["sename"]})

    def update_metadata(self) -> Dict[str, Any]:
        """完整的元数据更新流程：下载 + 重建索引"""
        result = self.download_metadata()
        if result["code"] != 0:
            return result
        return self.rebuild_faiss_index()

    def _correct_spelling(self, text: str) -> str:
        """错别字纠正 - 已禁用（Autochecker4Chinese 已移除）

        原因：原纠错模块 Autochecker4Chinese 会误将正确的股票名称纠正为错误词汇
        例如："拓维信息" -> "拓展信息"

        该模块已被移除，直接返回原文。
        """
        # 直接返回原文，不进行纠错
        return text

    def _extract_entities_with_llm(self, question: str) -> List[Dict[str, str]]:
        """使用 LLM（百炼应用）进行实体抽取"""
        if not settings.LLM_BAILIAN_KEY or not settings.LLM_BAILIAN_APP_ID:
            print("⚠️ 百炼 API Key 未配置，跳过 LLM 实体抽取")
            return []

        try:
            from dashscope import Application
            response = Application.call(
                api_key=settings.LLM_BAILIAN_KEY,
                app_id=settings.LLM_BAILIAN_APP_ID,
                prompt=question
            )

            if response.status_code == 200:
                content = response.output.text
                import re
                json_match = re.search(r'\[.*\]', content, re.DOTALL)
                if json_match:
                    return json.loads(json_match.group())
            else:
                print(f"LLM 调用失败: status_code={response.status_code}, message={response.message}")
        except Exception as e:
            print(f"LLM entity extraction error: {e}")

        return []

    def _search_code(self, code: str) -> tuple:
        """根据代码查询"""
        for idx, item in enumerate(self._stcode_type):
            for stcode, stype in item.items():
                if stcode == code or stcode == f'SH{code}' or stcode == f'SZ{code}':
                    name_item = self._stcode_name[idx].get(stcode)
                    return stype, stcode, name_item
        return None, None, None

    def _search_stcode(self, stcode: str) -> tuple:
        """根据股票代码查询名称和类型"""
        for idx, item in enumerate(self._stcode_name):
            for code, name in item.items():
                if code == stcode:
                    type_item = self._stcode_type[idx].get(stcode)
                    return name, type_item
        return None, None

    def _re_search(self, sename: str, type_target: Optional[str] = None) -> tuple:
        """实体名称硬匹配"""
        type_priority = {
            "stock": 4,
            "sector": 3,
            "index": 2,
            "futures": 1
        }

        if type_target and type_target in type_priority:
            max_priority = max(type_priority.values()) + 1
            type_priority[type_target] = max_priority

        results = []

        for item in self._symbols_name:
            for symbol, name in item.items():
                if name == sename:
                    idx = self._symbols_name.index(item)
                    re_stcode = None
                    re_type = None
                    if idx < len(self._symbols_stcode):
                        re_stcode = self._symbols_stcode[idx].get(symbol)
                    if idx < len(self._symbols_type):
                        re_type = self._symbols_type[idx].get(symbol)
                    results.append((type_priority.get(re_type, 0), re_stcode, name, re_type))

        if not results:
            return None, None, None

        results.sort(key=lambda x: (-x[0]))
        _, best_id, best_name, best_type = results[0]

        if type_target is not None and type_target != best_type:
            return None, None, None

        return best_name, best_id, best_type

    def _search_vector(self, query: str, type_target: Optional[str] = None, threshold: float = 0.85) -> tuple:
        """向量相似度检索 - 调用原始 search_vector_class"""
        if not hasattr(self, '_search_vector_instance') or self._search_vector_instance is None:
            self._lazy_initialize()

        try:
            result = self._search_vector_instance.search_vector_priority(query, type_target)
            return result
        except Exception as e:
            print(f"Vector search error: {e}")
            return None, None, None

    def _normalize_entity(self, raw_entity: Dict[str, str]) -> Optional[Dict[str, str]]:
        """实体归一化"""
        name = raw_entity.get("name", "")
        entity_type = raw_entity.get("entity", "")

        if not name:
            return None

        if name.isdigit():
            st_type, stcode, stcode_name = self._search_code(name)
            if stcode and stcode_name and st_type:
                return {"name": stcode_name, "code": stcode, "type": st_type}
            return None

        re_name, re_stcode, re_type = self._re_search(name, type_target=entity_type)
        if re_name and re_type is not None:
            return {"name": re_name, "code": re_stcode, "type": re_type}

        vc_stcode, vc_stcode_name, vc_type = self._search_vector(name, type_target=entity_type)
        if vc_stcode and (vc_stcode_name or vc_type):
            return {"name": vc_stcode_name, "code": vc_stcode, "type": vc_type}
        elif vc_stcode and not vc_stcode_name and not vc_type:
            st_type, stcode, stcode_name = self._search_code(vc_stcode)
            if stcode_name and st_type:
                return {"name": stcode_name, "code": stcode, "type": st_type}
        
        if entity_type:
            vc_stcode, vc_stcode_name, vc_type = self._search_vector(name)
            if vc_stcode and (vc_stcode_name or vc_type):
                return {"name": vc_stcode_name, "code": vc_stcode, "type": vc_type}
            elif vc_stcode and not vc_stcode_name and not vc_type:
                st_type, stcode, stcode_name = self._search_code(vc_stcode)
                if stcode_name and st_type:
                    return {"name": stcode_name, "code": stcode, "type": st_type}
 
        return None

    def _get_parameters_schema(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": "entity_recognition",
                "description": "金融实体识别工具，识别用户问题中的股票、板块、期货、指数等实体，支持错别字纠正和实体归一化",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "question": {
                            "type": "string",
                            "description": "用户的问题文本，需要进行实体识别"
                        },
                        "enable_correction": {
                            "type": "boolean",
                            "description": "是否启用错别字纠正，默认True",
                            "default": True
                        }
                    },
                    "required": ["question"]
                }
            }
        }

    async def execute(self, **kwargs) -> Dict[str, Any]:
        """执行实体识别"""
        if not self._initialized:
            self.initialize()

        question = kwargs.get("question", "")
        enable_correction = kwargs.get("enable_correction", True)

        if not question:
            return {
                "code": 1,
                "msg": "Question is required",
                "data": []
            }

        result = self._execute_sync(question, enable_correction)
        return result

    def _execute_sync(self, question: str, enable_correction: bool) -> Dict[str, Any]:
        # ===== 调试：打印调用路径 =====
        print("\n" + "="*60)
        print("🔧 [EntityRecognitionTool._execute_sync] 被调用")
        print(f"   调用来源: entity-recognition 目录")
        print(f"   skill_base_path: {self._get_skill_base_path()}")
        print("="*60)
        
        try:
            if enable_correction:
                corrected_question = self._correct_spelling(question)
                print(f"   错别字纠正: {question} -> {corrected_question}")
            else:
                corrected_question = question

            raw_entities = self._extract_entities_with_llm(corrected_question)
            print(f"   LLM提取实体: {raw_entities}")

            normalized_entities = []
            seen_codes = set()

            for raw_entity in raw_entities:
                normalized = self._normalize_entity(raw_entity)
                if normalized and normalized["code"] not in seen_codes:
                    normalized_entities.append(normalized)
                    seen_codes.add(normalized["code"])

            print(f"   归一化实体: {normalized_entities}")
            print("="*60 + "\n")

            return {
                "code": 0,
                "msg": "Success",
                "data": normalized_entities
            }
        except Exception as e:
            import traceback
            print(f"EntityRecognitionTool execute error: {e}")
            traceback.print_exc()
            return {
                "code": 1,
                "msg": str(e),
                "data": []
            }
