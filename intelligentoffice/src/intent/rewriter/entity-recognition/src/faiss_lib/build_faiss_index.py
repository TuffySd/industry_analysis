import json,pickle
import faiss
import numpy as np
from sentence_transformers import SentenceTransformer
import os
from src.config import logger
from src.config import CONFIG
# from src.library.logging import logger


base_path=os.path.dirname(os.path.abspath(__file__))

class  update_data_faiss_class():
    def __init__(self):
        raw_json =base_path+'/../data/named_datasets.json'
        self.model_path=base_path+'/../../m3e-small'
        with open(raw_json, 'r', encoding='utf-8 ') as f:
            self.data = json.load(f)

        self.OSS_url = CONFIG['OSS.OSS_url']

    def preprocess_faiss_data(self):
        # 2. 把所有 sename 收集到一个 list，同时保留对应 id（stcode 或 symbol）
        names, codes = [], []
        for top_key in self.data:                # sector / stock / futures / index
            for k, v in self.data[top_key].items():
                names.append(v["sename"])
                codes.append(v["stcode"])   # 取 stcode，没有则用 symbol
                for alias in v.get("extra", {}).get("bm", []):
                    names.append(alias)
                    codes.append(v.get("stcode"))
                for alias in v.get("extra", {}).get("cym", []):
                    names.append(alias)
                    codes.append(v.get("stcode"))

        # 3. 向量化
        model = SentenceTransformer(self.model_path)
        vectors = model.encode(names, normalize_embeddings=True)

        # 4. 构建 Faiss 索引（IndexFlatIP 需要向量已归一化，结果等价余弦相似度）
        dim = vectors.shape[1]
        index = faiss.IndexFlatIP(dim)       # 内积 = 余弦相似度（向量已 L2 归一化）
        index.add(np.asarray(vectors.astype('float32')))

        # ===== 2. 保存索引本体 =====
        faiss.write_index(index, base_path+"/faiss_index/sename_index.faiss")

        # ===== 3. 保存 id 映射（index 下标 -> stcode/symbol） =====
        with open(base_path+"/faiss_index/sename_ids.pkl", "wb") as f:
            pickle.dump(codes, f)

        # ===== 4. 可选：保存 sename 列表 =====
        with open(base_path+"/faiss_index/sename_names.pkl", "wb") as f:
            pickle.dump(names, f)

        logger.info("已写入：sename_index.faiss, sename_ids.pkl, sename_names.pkl")
        return True


    def dowmload_metadata(self):
        import requests
        import os
        oss_url = self.OSS_url

        # 本地目录与文件名
        local_dir = base_path+"/../data"
        local_file_path = os.path.join(local_dir, os.path.basename(oss_url))
        # 下载文件
        response = requests.get(oss_url)
        response.raise_for_status()  # 确保下载成功

        # 保存并覆盖本地同名文件
        with open(local_file_path, "wb") as f:
            f.write(response.content)

        logger.info(f"元数据已从oss下载并覆盖到 {local_file_path}")

# ipdata=update_data_faiss_class()
# ipdata.preprocess_faiss_data()8