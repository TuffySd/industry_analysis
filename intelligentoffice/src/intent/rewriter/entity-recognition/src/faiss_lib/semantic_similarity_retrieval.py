import faiss, pickle
from sentence_transformers import SentenceTransformer
import os,json
import threading
base_path=os.path.dirname(os.path.abspath(__file__))

from src.config import logger

class search_vector_class():
    _model_instance = None
    _lock = threading.Lock()

    def __init__(self):
        self.model_path=base_path+'/../../m3e-small'
        # 读索引
        self.index = faiss.read_index(base_path+"/faiss_index/sename_index.faiss")
        # 读映射
        with open(base_path+"/faiss_index/sename_ids.pkl", "rb") as f:
            self.ids = pickle.load(f)
        # 如需要 sename
        with open(base_path+"/faiss_index/sename_names.pkl", "rb") as f:
            self.names = pickle.load(f)
        # self.model = SentenceTransformer(self.model_path)
        # self.model = SentenceTransformer(self.model_path, device='cpu',local_files_only=True)
        if search_vector_class._model_instance is None:
            with search_vector_class._lock:
                if search_vector_class._model_instance is None:
                    logger.info('加载 SentenceTransformer 模型中...')
                    search_vector_class._model_instance = SentenceTransformer(self.model_path, device="cpu")
        self.model = search_vector_class._model_instance
        raw_json = base_path + '/../data/named_datasets.json'
        with open(raw_json, 'r', encoding='utf-8') as f:
            raw_json_data = json.load(f)
        self.symbols_type = []
        self.stcode_type = []
        self.symbols_stcode = []
        self.stcode_name = []
        self.symbols_name = []
        for top_key in raw_json_data:  # sector / stock / futures / index
            for k, v in raw_json_data[top_key].items():
                self.symbols_name.append({v["symbol"]:v["sename"]})
                self.symbols_type.append({v["symbol"]:top_key})
                self.stcode_type.append({v["stcode"]:top_key})
                self.symbols_stcode.append({v["symbol"]:v["stcode"]})
                self.stcode_name.append({v["stcode"]:v["sename"]})
        logger.info("SearchVectorClass init successfully!")

    def re_search(self,sename,type_target=None):
        # 实体名称硬匹配逻辑：
        # 基础优先级
        type_priority = {
                    "stock": 4,
                    "sector": 3,
                    "index": 2,
                    "futures": 1
                }
        # 如果指定了 type_target，把它的优先级调到最高
        if type_target and type_target in type_priority:
            max_priority = max(type_priority.values()) + 1
            type_priority[type_target] = max_priority
        results = []

        for item in self.symbols_name:
            for symbol, name in item.items():
                if name == sename:  # 或者用 if name in sename:

                    # 找 stcode 和 type（直接通过同索引位置取）
                    idx = self.symbols_name.index(item)
                    re_stcode = None
                    re_type = None
                    if idx < len(self.symbols_stcode):
                        re_stcode = self.symbols_stcode[idx].get(symbol)
                    if idx < len(self.symbols_type):
                        re_type = self.symbols_type[idx].get(symbol)
                    results.append((type_priority.get(re_type, 0), re_stcode, name, re_type))

        if not results:
            return None, None, None

        # 按动态优先级降序
        results.sort(key=lambda x: (-x[0]))
        _,  best_id, best_name, best_type = results[0]
        if type_target is not None and type_target != best_type:
            return None, None, None

        return best_name, best_id, best_type


    def search_vector(self,query):
        q_vec = self.model.encode([query], normalize_embeddings=True).astype('float32')# 向量化后的 float32 numpy 数组
        D, I = self.index.search(q_vec, k=5)
        ids_1_list=[]
        names_1_list=[]
        for score, idx in zip(D[0], I[0]):
            # print(self.ids[idx], self.names[idx], score)
            ids_1=self.ids[idx]
            names_1=self.names[idx]
            score_1=score
            if score_1>0.85:
                ids_1_list.append(ids_1)
                names_1_list.append(names_1)
        return ids_1_list,names_1_list
            # else:
            #     return ids_1,names_1

    def search_vector_priority(self, query, type_target=None):
        q_vec = self.model.encode([query], normalize_embeddings=True).astype('float32')
        D, I = self.index.search(q_vec, k=10)

        # 基础优先级
        type_priority = {
            "stock": 4,
            "sector": 3,
            "index": 2,
            "futures": 1
        }

        # 如果指定了 type_target，把它的优先级调到最高
        if type_target and type_target in type_priority:
            max_priority = max(type_priority.values()) + 1
            type_priority[type_target] = max_priority

        results = []
        for score, idx in zip(D[0], I[0]):
            if score > 0.85:
                ids_1 = self.ids[idx]
                names_1, type_1 = self.search_stcode(ids_1)
                if type_target:
                    results.append((type_priority.get(type_1, 0), score, ids_1, names_1, type_1))
                else:
                    results.append((score, type_priority.get(type_1, 0), ids_1, names_1, type_1))

        if not results:
            return None, None, None

        # 先按 score 降序，再按动态
        # 优先级降序
        results.sort(key=lambda x: (-x[0], -x[1]))

        _, _, best_id, best_name, best_type = results[0]

        # if not results:
        if type_target is not None and type_target != best_type:
            return None, None, None
        return best_id, best_name, best_type

    def classify_text(self,text: str) -> str | None:
        # 映射字典（关键词 -> 分类）
        mapping = {
            "板块": "sector",
            "股票": "stock",
            "期货": "futures",
            "指数": "index"
        }

        for keyword, category in mapping.items():
            if keyword in text:
                return category  # 匹配到就返回对应分类

        return None  # 没有匹配则返回 None

    def search_code(self,symbol):
        type = next((item[symbol] for item in self.symbols_type if symbol in item), None)
        stcode=next((item[symbol] for item in self.symbols_stcode if symbol in item), None)
        stcode_name = next((item[stcode] for item in self.stcode_name if stcode in item), None)
        return type,stcode,stcode_name

    def search_stcode(self,stcode):
        stcode_name = next((item[stcode] for item in self.stcode_name if stcode in item), None)
        type = next((item[stcode] for item in self.stcode_type if stcode in item), None)
        return stcode_name,type


# search_vector_class=search_vector_class()
# type,stcode,name=search_vector_class.search_code('994249')
# query = '万科'
# ids_1,names_1=search_vector_class.search_vector(query)
# stcode_name=search_vector_class.search_stcode(ids_1)
# print(ids_1)
# print(stcode_name)


