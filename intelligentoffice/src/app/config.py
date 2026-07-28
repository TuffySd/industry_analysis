import os
import socket
import base64
import binascii
from gmssl import sm2
from typing import Literal
from urllib.parse import quote_plus
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from loguru import logger

APP_PATH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_PATH = os.path.dirname(APP_PATH)


def decrypt_python_sm2(encrypted_data_base64, private_key, public_key):
    sm2_crypt_class = sm2.CryptSM2(private_key=private_key, public_key=public_key)
    # base64解码
    encrypted_data_base64_decode = base64.b64decode(encrypted_data_base64)
    # 解密
    encrypted_data_base64_decode_decrypted = sm2_crypt_class.decrypt(encrypted_data_base64_decode)
    # base64解码
    encrypted_data_base64_decode_decrypted_decode = base64.b64decode(encrypted_data_base64_decode_decrypted)
    # 转str
    original_message = encrypted_data_base64_decode_decrypted_decode.decode()
    return original_message


def get_ip_address():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    finally:
        s.close()


class Settings(BaseSettings):
    APP_PATH: str = APP_PATH
    BASE_PATH: str = BASE_PATH

    # API Settings
    API_V1_PREFIX: str = os.getenv("API_V1_PREFIX", "/api")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "your-secret-key-change-in-production")
    ALGORITHM: str = os.getenv("ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "10080"))  # 7 days

    # Uvicorn Workers Settings
    UVICORN_WORKERS: int = int(os.getenv("UVICORN_WORKERS", "10"))

    # PostgreSQL Settings (统一数据库)
    PG_HOST: str = os.getenv("PG_HOST", "127.0.0.1")
    PG_PORT: int = int(os.getenv("PG_PORT", "5432"))
    PG_DATABASE: str = os.getenv("PG_DATABASE", "agentscope")
    PG_USER: str = os.getenv("PG_USER", "agentscope")
    PG_PASSWORD: str = os.getenv("PG_PASSWORD", "YWxpMTIzNDU2")
    PG_POOL_SIZE: int = int(os.getenv("PG_POOL_SIZE", "10"))
    PG_MAX_OVERFLOW: int = int(os.getenv("PG_MAX_OVERFLOW", "20"))

    # ---------- 数据库高可用：主备自动切换 ----------
    # PG_HOST_STANDBY 留空时不启用高可用，系统仅使用主库（默认关闭，零回归）
    PG_HOST_STANDBY: str = os.getenv("PG_HOST_STANDBY", "")
    PG_PORT_STANDBY: int = int(os.getenv("PG_PORT_STANDBY", "0"))   # 0 表示复用主库端口
    DB_FAILOVER_THRESHOLD: int = int(os.getenv("DB_FAILOVER_THRESHOLD", "3"))          # 连续探测失败阈值
    DB_FAILOVER_CHECK_INTERVAL: int = int(os.getenv("DB_FAILOVER_CHECK_INTERVAL", "10"))  # 探测间隔（秒）
    DB_FAILOVER_AUTO_RECOVERY: bool = os.getenv("DB_FAILOVER_AUTO_RECOVERY", "true").lower() == "true"

    PG_PROMOTE_USER: str = os.getenv("PG_PROMOTE_USER", "postgres")
    PG_PROMOTE_PASSWORD: str = os.getenv("PG_PROMOTE_PASSWORD", "bWFzdGVycGFzcw==")

    @field_validator("PG_PASSWORD", "REDIS_PASSWORD", "PG_PROMOTE_PASSWORD", mode="before")
    @classmethod
    def decode_base64_password(cls, value: str) -> str:
        if value is None:
            return value

        value = str(value).strip()
        if not value:
            return value

        try:
            return base64.b64decode(value, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError) as exc:
            raise ValueError("password fields must be valid base64-encoded UTF-8 strings") from exc

    @property
    def database_url(self) -> str:
        """构建 PostgreSQL 异步连接 URL"""
        user = quote_plus(self.PG_USER)
        password = quote_plus(self.PG_PASSWORD)
        return f"postgresql+asyncpg://{user}:{password}@{self.PG_HOST}:{self.PG_PORT}/{self.PG_DATABASE}"

    @property
    def standby_database_url(self) -> str | None:
        """备库连接 URL；PG_HOST_STANDBY 留空时返回 None（不启用高可用）"""
        if not self.PG_HOST_STANDBY:
            return None
        port = self.PG_PORT_STANDBY if self.PG_PORT_STANDBY else self.PG_PORT
        return f"postgresql+asyncpg://{self.PG_USER}:{self.PG_PASSWORD}@{self.PG_HOST_STANDBY}:{port}/{self.PG_DATABASE}"

    # Redis Cluster Settings
    REDIS_CLUSTER_NODES: str = os.getenv(
        "REDIS_CLUSTER_NODES",
        "127.0.0.1:7000,127.0.0.1:7001,127.0.0.1:7002,127.0.0.1:7003,127.0.0.1:7004,127.0.0.1:7005",
    )
    REDIS_USERNAME: str = os.getenv("REDIS_USERNAME", "")
    REDIS_PASSWORD: str = os.getenv("REDIS_PASSWORD", "")

    # (PostgreSQL 配置已统一至上方 PG_* 字段，mem0 和长期记忆均复用同一实例)

    # Memory Save Mode: 'question_only' or 'question_answer'
    MEMORY_SAVE_MODE: Literal["question_only", "question_answer"] = os.getenv(
        "MEMORY_SAVE_MODE",
        "question_answer",
    )

    # Short-term memory Redis TTL（sliding，每次读写续期；默认 24h）
    STM_REDIS_TTL_SECONDS: int = int(os.getenv("STM_REDIS_TTL_SECONDS", "86400"))

    # Step 4 历史注入：STM 优先开关。命中（STM 中能找到与 PG 最后一条 user 同 content 的消息）
    # 只注入 STM 内容并跳过 in-flight LLM 二次摘要；未命中则回退 PG 兜底路径。
    # 注入条数与单条截断复用 INTENT_HISTORY_RECENT_TURNS / INTENT_HISTORY_MAX_CONTENT_LENGTH。
    USE_STM_FOR_HISTORY: bool = os.getenv("USE_STM_FOR_HISTORY", "true").lower() == "true"

    # 用户画像 LLM 智能抽取（ProfileLLMExtractor）
    ENABLE_PROFILE_LLM_EXTRACTION: bool = os.getenv("ENABLE_PROFILE_LLM_EXTRACTION", "true").lower() == "true"
    # LLM 画像抽取冷却（秒）：同一用户两次 LLM 抽取的最小间隔，期内重复消息不再触发抽取，降本限频
    PROFILE_EXTRACT_COOLDOWN_SECONDS: int = int(os.getenv("PROFILE_EXTRACT_COOLDOWN_SECONDS", "120"))
    # 画像注入最少字段数：画像非空字段数 >= 该值时才把画像拼进 system prompt，避免空/稀疏画像污染上下文
    PROFILE_INJECTION_MIN_FIELDS: int = int(os.getenv("PROFILE_INJECTION_MIN_FIELDS", "1"))
    # 用户画像候选晋升阈值：候选值被观察到的次数 >= 该值时，view 工具才提示升为已确认偏好
    PROFILE_CANDIDATE_MIN_COUNT: int = int(os.getenv("PROFILE_CANDIDATE_MIN_COUNT", "3"))

    # 长期记忆注入 system prompt（pgvector 向量检索召回 top_k 条，拼到 base_prompt）
    ENABLE_LTM_INJECTION: bool = os.getenv("ENABLE_LTM_INJECTION", "true").lower() == "true"
    LTM_INJECTION_TOP_K: int = int(os.getenv("LTM_INJECTION_TOP_K", "3"))

    # embedding 维度：bge-m3 是 1024；切到 text-embedding-v2 这类模型需改为 1536
    EMBEDDING_DIM: int = int(os.getenv("EMBEDDING_DIM", "1024"))

    # LLM Provider Settings
    LLM_PROVIDER: Literal["dashscope", "openai", "ollama"] = os.getenv("LLM_PROVIDER", "dashscope")
    # 完整 Authorization header 值；支持 `Bearer sk-...` 和内网原始 token。
    LLM_AUTHORIZATION: str = os.getenv("LLM_AUTHORIZATION", "")

    # DashScope Settings
    DASHSCOPE_API_KEY: str = LLM_AUTHORIZATION or os.getenv("DASHSCOPE_API_KEY", "")
    DASHSCOPE_MODEL: str = os.getenv("DASHSCOPE_MODEL", "qwen3.5-flash")
    DASHSCOPE_BASE_URL: str = os.getenv("DASHSCOPE_BASE_URL", "https://api.juheai.top/v1")
    LLM_URL: str = os.getenv("LLM_URL", "https://api.juheai.top/v1/chat/completions")

    DASHSCOPE_API_KEY_397: str = LLM_AUTHORIZATION or os.getenv("DASHSCOPE_API_KEY_397", "")
    DASHSCOPE_MODEL_397: str = os.getenv("DASHSCOPE_MODEL_397", "qwen3.5-flash")
    DASHSCOPE_BASE_URL_397: str = os.getenv("DASHSCOPE_BASE_URL_397", "https://api.juheai.top/v1")
    LLM_URL_397: str = os.getenv("LLM_URL_397", "https://api.juheai.top/v1/chat/completions")

    LLM_BAILIAN_KEY: str = os.getenv("LLM_BAILIAN_KEY", "")
    LLM_BAILIAN_APP_ID: str = os.getenv("LLM_BAILIAN_APP_ID", "")
    LLM_WORDRECOGNITION_OSS_URL: str = os.getenv("LLM_WORDRECOGNITION_OSS_URL", "https://hsmnews-test.dzh.com.cn/qa_engine/named_datasets.json")

    ## 图片解析模型
    PIC_REC_MODEL_API_KEY: str = os.getenv("PIC_REC_MODEL_API_KEY", "")
    PIC_REC_MODEL_URL: str = os.getenv("PIC_REC_MODEL_URL", "")
    PIC_REC_MODEL_NAME: str = os.getenv("PIC_REC_MODEL_NAME", "")

    # 财报复杂表格识别专用多模态模型。URL、鉴权和模型名均独立配置；
    # URL/API_KEY 缺失时由场景工具安全失败，不回退到主模型或图片识别服务。
    FINANCIAL_REPORT_MODEL_API_KEY: str = ""
    FINANCIAL_REPORT_MODEL_URL: str = ""
    FINANCIAL_REPORT_MODEL_NAME: str = "qwen3.5-flash"

    # 内网 MCP OAuth2 凭据只允许由运行环境注入，禁止在源码或 JSON 中硬编码。
    INTERNAL_MCP_CLIENT_ID: str = os.getenv("INTERNAL_MCP_CLIENT_ID", "")
    INTERNAL_MCP_CLIENT_SECRET: str = os.getenv("INTERNAL_MCP_CLIENT_SECRET", "")
    INTERNAL_MCP_TOKEN_URL: str = os.getenv(
        "INTERNAL_MCP_TOKEN_URL", "http://10.15.108.126:5626/oauth2/token"
    )

    CLASSIFER_MODEL_API_KEY: str = LLM_AUTHORIZATION or os.getenv("CLASSIFER_MODEL_API_KEY", "")
    CLASSIFER_MODEL_MODEL: str = os.getenv("CLASSIFER_MODEL_MODEL", "qwen3.5-flash")
    CLASSIFER_MODEL_BASE_URL: str = os.getenv("CLASSIFER_MODEL_BASE_URL", "https://api.juheai.top/v1")

    #翻译模型
    HUNYUAN_MODEL_NAME: str = os.getenv("HUNYUAN_MODEL_NAME", "")
    HUNYUAN_MODEL_URL: str = os.getenv("HUNYUAN_MODEL_URL", "")
    HUNYUAN_MODEL_API_KEY: str = os.getenv("HUNYUAN_MODEL_API_KEY", "")
    #文生图模型
    QWEN_IMAGE_URL: str = os.getenv("QWEN_IMAGE_URL", "")
    QWEN_API_KEY: str = os.getenv("QWEN_API_KEY", "")
    TEXT_TO_IMAGE_URL: str = os.getenv("TEXT_TO_IMAGE_URL", "")
    #图生图模型
    QWEN_IMAGE_EDIT_URL: str = os.getenv("QWEN_IMAGE_EDIT_URL", "")
    QWEN_IMAGE_EDIT_API_KEY: str = os.getenv("QWEN_IMAGE_EDIT_API_KEY", "")
    IMAGE_TO_IMAGE_URL: str = os.getenv("IMAGE_TO_IMAGE_URL", "")
    # OpenAI Settings
    OPENAI_API_KEY: str = LLM_AUTHORIZATION or os.getenv("OPENAI_API_KEY", "")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "qwen3.5-flash")
    OPENAI_BASE_URL: str = os.getenv("OPENAI_BASE_URL", "https://api.juheai.top/v1")

    @model_validator(mode="after")
    def apply_unified_llm_authorization(self):
        """统一覆盖各 OpenAI-compatible 调用链的完整 Authorization header。"""
        if self.LLM_AUTHORIZATION:
            self.DASHSCOPE_API_KEY = self.LLM_AUTHORIZATION
            self.DASHSCOPE_API_KEY_397 = self.LLM_AUTHORIZATION
            self.CLASSIFER_MODEL_API_KEY = self.LLM_AUTHORIZATION
            self.OPENAI_API_KEY = self.LLM_AUTHORIZATION
        return self

    # Ollama Settings
    OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "llama3.2")

    # AgentScope Java Service Settings
    AGENTSCOPE_JAVA_URL: str = os.getenv("AGENTSCOPE_JAVA_URL", "http://localhost:7001")
    AGENTSCOPE_JAVA_TOKEN: str = os.getenv("AGENTSCOPE_JAVA_TOKEN", "")

    # Java Backend URL (文件上传等转发)
    JAVA_BACKEND_URL: str = os.getenv("JAVA_BACKEND_URL", "")

    # 阿里云 OSS Settings（可选，未配置时文件上传回退到 Java 后端转发）
    OSS_ACCESS_KEY_ID: str = os.getenv("OSS_ACCESS_KEY_ID", "")
    OSS_ACCESS_KEY_SECRET: str = os.getenv("OSS_ACCESS_KEY_SECRET", "")
    OSS_BUCKET_NAME: str = os.getenv("OSS_BUCKET_NAME", "")
    OSS_ENDPOINT: str = os.getenv("OSS_ENDPOINT", "https://oss-cn-hangzhou.aliyuncs.com")
    OSS_PREFIX: str = os.getenv("OSS_PREFIX", "uploads")

    # CORS Settings
    CORS_ORIGINS: list[str] = os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")

    # Intent Execution Engine toggles
    ENABLE_ENTITY_RECOGNITION: bool = os.getenv("ENABLE_ENTITY_RECOGNITION", "true").lower() == "true"
    ENABLE_SEMANTIC_REWRITE: bool = os.getenv("ENABLE_SEMANTIC_REWRITE", "true").lower() == "true"
    ENABLE_TERM_NORMALIZATION: bool = os.getenv("ENABLE_TERM_NORMALIZATION", "true").lower() == "true"
    ENABLE_CONTEXT_ENRICHMENT: bool = os.getenv("ENABLE_CONTEXT_ENRICHMENT", "true").lower() == "true"
    ENABLE_INTENT_CLASSIFICATION: bool = os.getenv("ENABLE_INTENT_CLASSIFICATION", "true").lower() == "true"
    ENABLE_STRATEGY_EXECUTION: bool = os.getenv("ENABLE_STRATEGY_EXECUTION", "true").lower() == "true"

    # Intent history context (注入意图识别 prompt 的最近若干轮历史消息)
    INTENT_HISTORY_RECENT_TURNS: int = int(os.getenv("INTENT_HISTORY_RECENT_TURNS", "12"))
    INTENT_HISTORY_MAX_CONTENT_LENGTH: int = int(os.getenv("INTENT_HISTORY_MAX_CONTENT_LENGTH", "2000"))

    # Risk Control Base Settings
    RISK_CONTROL_ENABLED: bool = os.getenv("RISK_CONTROL_ENABLED", "true").lower() == "true"
    RISK_MAX_INPUT_LENGTH: int = int(os.getenv("RISK_MAX_INPUT_LENGTH", "80000"))
    RISK_RATE_LIMIT_GUEST: int = int(os.getenv("RISK_RATE_LIMIT_GUEST", "20"))      # per minute
    RISK_RATE_LIMIT_USER: int = int(os.getenv("RISK_RATE_LIMIT_USER", "60"))       # per minute
    RISK_RATE_LIMIT_VIP: int = int(os.getenv("RISK_RATE_LIMIT_VIP", "120"))       # per minute

    # ESF 网关（必须经由转发服务中转，无法直连）
    # 业务字段（ServiceAdr / ServiceAction / SourceSysId / ConsumerId / SrvicName1）由各 tool 自维护
    ESF_GATEWAY_URL: str = os.getenv("ESF_GATEWAY_URL", "")
    ESF_MAC_SECRET: str = os.getenv("ESF_MAC_SECRET", "znwd-esf-mac-secret-key")
    ESF_MAC_ORG_ID: str = os.getenv("ESF_MAC_ORG_ID", "9993")
    ESF_TRAN_TELLER_NO: str = os.getenv("ESF_TRAN_TELLER_NO", "system")
    ESF_BRANCH_ID: str = os.getenv("ESF_BRANCH_ID", "0744")
    ESF_TERMINAL_CODE: str = os.getenv("ESF_TERMINAL_CODE", "")
    ESF_TOKEN1: str = os.getenv("ESF_TOKEN1", "")
    ESF_TIMEOUT: int = int(os.getenv("ESF_TIMEOUT", "50"))
    TOKEN1: str = os.getenv("TOKEN1", "0123456789101112")

    # 就餐二维码 H5 地址（prod / uat 通过 .env 切换具体值）
    DINING_QRCODE_URL: str = os.getenv("DINING_QRCODE_URL", "")

    # 一卡通工作地查询服务（直连 / 不走 ESF），与 EMPLOYEE_INFO_URL 同 host 不同 path
    YIKATONG_WORKPLACE_URL: str = os.getenv("YIKATONG_WORKPLACE_URL", "http://10.134.105.12:7896/spell_check")

    # 工作城市 → 默认就餐地点映射（原始 JSON 字符串）。
    DINING_DEFAULT_SPOT: str = os.getenv("DINING_DEFAULT_SPOT", "[]")

    # 文档转换服务
    DOCUMENT_TRANSFER_URL: str = os.getenv("DOCUMENT_TRANSFER_URL", "http://10.134.112.135:7896/documentCenter/transfer")

    # 员工信息查询服务
    #EMPLOYEE_INFO_URL: str = os.getenv("EMPLOYEE_INFO_URL", "http://10.134.105.12:7896/utilService")
    EMPLOYEE_INFO_URL: str = os.getenv("EMPLOYEE_INFO_URL", "http://21.64.208.62:30566/utilService")
    # Risk Control of Shumei API Settings (数美内容审核)
    SHUMEI_API_URL: str = os.getenv("SHUMEI_API_URL", "https://api-text-sh.fengkongcloud.com")
    SHUMEI_APP_ID: str = os.getenv("SHUMEI_APP_ID", "default")
    SHUMEI_ACCESS_KEY: str = os.getenv("SHUMEI_ACCESS_KEY", "")
    SHUMEI_TEXT_API: str = os.getenv("SHUMEI_TEXT_API", "/v2/saas/anti_fraud/text")
    SHUMEI_IMAGE_API: str = os.getenv("SHUMEI_IMAGE_API", "/v1/image/check")
    SHUMEI_TIMEOUT: int = int(os.getenv("SHUMEI_TIMEOUT", "5"))
    # Logging Settings
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    LOG_DIR: str = os.getenv("LOG_DIR", os.path.join(BASE_PATH, "logs"))
    LOG_RETENTION_DAYS: int = int(os.getenv("LOG_RETENTION_DAYS", "3"))
    LOG_MAX_SIZE_MB: int = int(os.getenv("LOG_MAX_SIZE_MB", "100"))


    ## ---------------知识问答配置项 BEGIN--------------------
    # Java ESF Service URL
    KLG_CALL_ESF_URL: str = os.getenv("KLG_CALL_ESF_URL", "http://10.191.60.75:8135/intelligent-assistant/inner/icp/if/v1/commonGateway")

    # Common ESF Service Config
    ESF_SERVICE_ADR: str = os.getenv("ESF_SERVICE_ADR", "http://esb.spdbbiz.com/services/S120021484")
    ESF_SERVICE_ACTION: str = os.getenv("ESF_SERVICE_ACTION", "urn:/AIIfcCptyGtwStmSvc")
    # ESF_BRANCH_ID: str = os.getenv("ESF_BRANCH_ID", "0744")
    # ESF_TRAN_TELLER_NO: str = os.getenv("ESF_TRAN_TELLER_NO", "11001684")

    # BGE Embedding ESF Config
    KLG_EMBEDDING_ESF_API: str = os.getenv("KLG_EMBEDDING_ESF_API", "bge-m3-fengxian-new")
    KLG_EMBEDDING_ESF_CONSUMER_SYS_ID: str = os.getenv("KLG_EMBEDDING_ESF_CONSUMER_SYS_ID", "07440001")
    KLG_EMBEDDING_ESF_SOURCE_SYS_ID: str = os.getenv("KLG_EMBEDDING_ESF_SOURCE_SYS_ID", "05600004")
    KLG_EMBEDDING_ESF_RESPONSE_PATH: str = os.getenv("KLG_EMBEDDING_ESF_RESPONSE_PATH", "data.data.0.embedding")

    # BGE Rerank ESF Config
    KLG_RERANK_URL: str = os.getenv("KLG_RERANK_URL", "http://10.191.12.51:8088/Others/bge-rerank-zh")
    KLG_RERANK_ESF_API: str = os.getenv("KLG_RERANK_ESF_API", "bge-rerank-zh-new")
    KLG_RERANK_ESF_CONSUMER_SYS_ID: str = os.getenv("KLG_RERANK_ESF_CONSUMER_SYS_ID", "07440001")
    KLG_RERANK_ESF_SOURCE_SYS_ID: str = os.getenv("KLG_RERANK_ESF_SOURCE_SYS_ID", "05600004")
    RERANK_THRESHOLD: float = float(os.getenv("RERANK_THRESHOLD", "0.0"))


    # 群聊消息查询服务地址
    GROUP_MSG_EAP_BASE_URL: str = os.getenv("GROUP_MSG_EAP_BASE_URL", "")
    GROUP_MSG_HISEARCH_URL: str = os.getenv("GROUP_MSG_HISEARCH_URL", "")
    GROUP_MSG_CORPID: str = os.getenv("GROUP_MSG_CORPID", "")

    # RAG reference length limit
    REFERENCE_LEN: int = int(os.getenv("REFERENCE_LEN", "8000"))

    # TRS Database Config
    TRS_DATABASE_IP: str = os.getenv("TRS_DATABASE_IP", "21.64.192.161;21.64.192.114;21.64.192.80;21.64.192.60;21.64.192.27;21.64.192.52")
    TRS_DATABASE_PORT: int = int(os.getenv("TRS_DATABASE_PORT", "5555"))
    TRS_DATABASE_USER: str = os.getenv("TRS_DATABASE_USER", "kqa_vlg_user")
    TRS_DATABASE_DB: str = os.getenv("TRS_DATABASE_DB", "kep")
    TRS_DATABASE_NAME: str = os.getenv("TRS_DATABASE_NAME", "merge_gp_202506185")
    TRS_DATABASE_CRY_PD: str = os.getenv("TRS_DATABASE_CRY_PD", "ejCFd/UyRgYapH/Rml5rTRRmNebbmbugj9zwvKNc6TFcfhpd7jbKvdgmZBx+9/aJ2IW8BxDICt7RlZmnnuzr9QKudlTDCoTMHPRGlZHQEXUv5h5WW1yuKTA+Azab353n66L0rp3p/kvRoZFD")
    # 解密
    trs_pub_key: str = '046B0033E373E87F1E0A9BE9A4D05CDCD25D82474003E59945B83A0FE694CAA954ABC93C5ED0A75829EDB7711F7C428367891E94B2C0640EF40C63959D40DCAA9F'
    trs_pri_key: str = '008C8A7E5BE48F6D61A15D5A4E188C44C0FB8A462808DF6F40495A07912D62CA05'
    TRS_DATABASE_PD: str = decrypt_python_sm2(TRS_DATABASE_CRY_PD, trs_pri_key, trs_pub_key) if TRS_DATABASE_CRY_PD else 'no'
    PIC_URL_PRE: str = os.getenv('PIC_URL_PRE', 'http://21.64.209.197:8091/obs/download?filePath=')
    ## ---------------知识问答配置项 END--------------------

    #pandaAgent应用访问地址
    PANDA_AGENT_API_BASE_URL: str = os.getenv("PANDA_AGENT_API_BASE_URL","http://your-panda-agent-api-base-url.com")
    PANDA_AGENT_DEFAULT_USER_ID: str = os.getenv("PANDA_AGENT_DEFAULT_USER_ID","default_id")
    PANDA_AGENT_DEFAULT_CONVERSATION_ID: str = os.getenv("PANDA_AGENT_DEFAULT_CONVERSATION_ID","default_conversation_id")

    PUB_ACCOUNT_SERVICE_API_BASE_URL: str = os.getenv("PUB_ACCOUNT_SERVICE_API_BASE_URL","http://10.191.60.75:8135")

    # 日志回流服务（zntlogback）
    ZNTLOGBACK_BASE_URL: str = os.getenv("ZNTLOGBACK_BASE_URL", "http://your-zntlogback-host:port")
    ZNTLOGBACK_TIMEOUT: float = float(os.getenv("ZNTLOGBACK_TIMEOUT", "10"))

    model_config = {
        # Use absolute path based on this file's location
        # so .env is found regardless of working directory
        "env_file": os.path.join(BASE_PATH, ".env"),
        "extra": "ignore"
    }
    DOCUMENT_CONTENT_EXTRA_URL: str =  os.getenv("DOCUMENT_CONTENT_EXTRA_URL", "http://10.134.112.135:7896/documentCenter/transfer")
    YUYIN_CONTENT_EXTRA_URL: str = os.getenv("YUYIN_CONTENT_EXTRA_URL", "http://21.64.208.62:30566/offlineaudiototext")

    IMAGE_BASE64TOURL_URL: str = os.getenv("IMAGE_BASE64TOURL_URL", "http://21.19.32.231:30799/common_file")

    #会议室网关服务地址
    MEETINGROOM_URL: str = os.getenv("MEETINGROOM_URL", "")

    #会议纪要API地址
    MEETING_API_BASE_URL: str = os.getenv("MEETING_API_BASE_URL", "")

    # PPT导航-罗盘应用基础URL
    NAVIGATE_PPT_BASE_URL: str = os.getenv("NAVIGATE_PPT_BASE_URL", "")

    #日程网关服务地址
    SCHEDULE_URL: str = os.getenv("SCHEDULE_URL", "")

    #IPMP需求查询网关服务地址
    IPMP_GATEWAY_URL: str = os.getenv("IPMP_GATEWAY_URL", "http://21.32.16.20:7896/icp/if/v1/ipmp/direct/demand/query")
    IPMP_APP_NO: str = os.getenv("IPMP_APP_NO", "xxx")
    IPMP_APP_KEY: str = os.getenv("IPMP_APP_KEY", "xxx")

    # 应用导航 URL 配置（移动端）
    YKT_URL: str = os.getenv("YKT_URL", "")
    DINING_QRCODE_URL: str = os.getenv("DINING_QRCODE_URL", "")
    HR_PORTAL_URL: str = os.getenv("HR_PORTAL_URL", "")
    EMAIL_URL: str = os.getenv("EMAIL_URL", "")
    COCKPIT_URL: str = os.getenv("COCKPIT_URL", "")
    ICRM_URL: str = os.getenv("ICRM_URL", "")
    OA_URL: str = os.getenv("OA_URL", "")
    TRAVEL_URL: str = os.getenv("TRAVEL_URL", "")
    OPERATIONS_URL: str = os.getenv("OPERATIONS_URL", "")
    LOWCODE_URL: str = os.getenv("LOWCODE_URL", "")
    REIMBURSEMENT_URL: str = os.getenv("REIMBURSEMENT_URL", "")
    SAFETY_PRODUCTION_URL: str = os.getenv("SAFETY_PRODUCTION_URL", "")
    SMART_DINING_URL: str = os.getenv("SMART_DINING_URL", "")
    WITNESS_URL: str = os.getenv("WITNESS_URL", "")
    RETAIL_BATTLE_URL: str = os.getenv("RETAIL_BATTLE_URL", "")
    CORPORATE_SERVICE_URL: str = os.getenv("CORPORATE_SERVICE_URL", "")
    CORPORATE_CREDIT_URL: str = os.getenv("CORPORATE_CREDIT_URL", "")
    SMART_OPERATION_URL: str = os.getenv("SMART_OPERATION_URL", "")
    INTERNAL_MALL_URL: str = os.getenv("INTERNAL_MALL_URL", "")
    CALLPU_URL: str = os.getenv("CALLPU_URL", "")
    PUYIN_PRICING_URL: str = os.getenv("PUYIN_PRICING_URL", "")
    CASH_FORECAST_URL: str = os.getenv("CASH_FORECAST_URL", "")
    LAW_INTEGRATION_URL: str = os.getenv("LAW_INTEGRATION_URL", "")
    COMPLAINT_HANDLING_URL: str = os.getenv("COMPLAINT_HANDLING_URL", "")
    FINANCIAL_INTENSIVE_URL: str = os.getenv("FINANCIAL_INTENSIVE_URL", "")
    COMPASS_URL: str = os.getenv("COMPASS_URL", "")
    PUYIN_WEALTH_URL: str = os.getenv("PUYIN_WEALTH_URL", "")
    SMART_OFFICE_URL: str = os.getenv("SMART_OFFICE_URL", "")
    ONLINE_SIGN_URL: str = os.getenv("ONLINE_SIGN_URL", "")
    CARD_CENTER_VIEW_URL: str = os.getenv("CARD_CENTER_VIEW_URL", "")
    TIANJI_URL: str = os.getenv("TIANJI_URL", "")
    INTEGRATION_PLATFORM_URL: str = os.getenv("INTEGRATION_PLATFORM_URL", "")

    # 应用导航 URL 配置（PC端）
    YKT_PC_URL: str = os.getenv("YKT_PC_URL", "")
    DINING_QRCODE_PC_URL: str = os.getenv("DINING_QRCODE_PC_URL", "")
    HR_PORTAL_PC_URL: str = os.getenv("HR_PORTAL_PC_URL", "")
    EMAIL_PC_URL: str = os.getenv("EMAIL_PC_URL", "")
    COCKPIT_PC_URL: str = os.getenv("COCKPIT_PC_URL", "")
    ICRM_PC_URL: str = os.getenv("ICRM_PC_URL", "")
    OA_PC_URL: str = os.getenv("OA_PC_URL", "")
    TRAVEL_PC_URL: str = os.getenv("TRAVEL_PC_URL", "")
    OPERATIONS_PC_URL: str = os.getenv("OPERATIONS_PC_URL", "")
    LOWCODE_PC_URL: str = os.getenv("LOWCODE_PC_URL", "")
    REIMBURSEMENT_PC_URL: str = os.getenv("REIMBURSEMENT_PC_URL", "")
    SAFETY_PRODUCTION_PC_URL: str = os.getenv("SAFETY_PRODUCTION_PC_URL", "")
    SMART_DINING_PC_URL: str = os.getenv("SMART_DINING_PC_URL", "")
    WITNESS_PC_URL: str = os.getenv("WITNESS_PC_URL", "")
    RETAIL_BATTLE_PC_URL: str = os.getenv("RETAIL_BATTLE_PC_URL", "")
    CORPORATE_SERVICE_PC_URL: str = os.getenv("CORPORATE_SERVICE_PC_URL", "")
    CORPORATE_CREDIT_PC_URL: str = os.getenv("CORPORATE_CREDIT_PC_URL", "")
    SMART_OPERATION_PC_URL: str = os.getenv("SMART_OPERATION_PC_URL", "")
    INTERNAL_MALL_PC_URL: str = os.getenv("INTERNAL_MALL_PC_URL", "")
    CALLPU_PC_URL: str = os.getenv("CALLPU_PC_URL", "")
    PUYIN_PRICING_PC_URL: str = os.getenv("PUYIN_PRICING_PC_URL", "")
    CASH_FORECAST_PC_URL: str = os.getenv("CASH_FORECAST_PC_URL", "")
    LAW_INTEGRATION_PC_URL: str = os.getenv("LAW_INTEGRATION_PC_URL", "")
    COMPLAINT_HANDLING_PC_URL: str = os.getenv("COMPLAINT_HANDLING_PC_URL", "")
    FINANCIAL_INTENSIVE_PC_URL: str = os.getenv("FINANCIAL_INTENSIVE_PC_URL", "")
    COMPASS_PC_URL: str = os.getenv("COMPASS_PC_URL", "")
    PUYIN_WEALTH_PC_URL: str = os.getenv("PUYIN_WEALTH_PC_URL", "")
    SMART_OFFICE_PC_URL: str = os.getenv("SMART_OFFICE_PC_URL", "")
    ONLINE_SIGN_PC_URL: str = os.getenv("ONLINE_SIGN_PC_URL", "")
    CARD_CENTER_VIEW_PC_URL: str = os.getenv("CARD_CENTER_VIEW_PC_URL", "")
    TIANJI_PC_URL: str = os.getenv("TIANJI_PC_URL", "")
    INTEGRATION_PLATFORM_PC_URL: str = os.getenv("INTEGRATION_PLATFORM_PC_URL", "")

    # 应用导航 URL 配置（xlsx 新增 PC 端）
    AUDIT_PLATFORM_PC_URL: str = os.getenv("AUDIT_PLATFORM_PC_URL", "")
    TECH_MANAGEMENT_PC_URL: str = os.getenv("TECH_MANAGEMENT_PC_URL", "")
    PROCUREMENT_MANAGEMENT_PC_URL: str = os.getenv("PROCUREMENT_MANAGEMENT_PC_URL", "")
    EXECUTIVE_SYSTEM_PC_URL: str = os.getenv("EXECUTIVE_SYSTEM_PC_URL", "")
    METADATA_MANAGEMENT_PC_URL: str = os.getenv("METADATA_MANAGEMENT_PC_URL", "")
    COMPLIANCE_CONTROL_PC_URL: str = os.getenv("COMPLIANCE_CONTROL_PC_URL", "")
    ACCESS_CONTROL_PC_URL: str = os.getenv("ACCESS_CONTROL_PC_URL", "")
    USER_MANAGEMENT_PC_URL: str = os.getenv("USER_MANAGEMENT_PC_URL", "")
    MARKETING_PROJECT_PC_URL: str = os.getenv("MARKETING_PROJECT_PC_URL", "")
    DOCUMENT_SYSTEM_PC_URL: str = os.getenv("DOCUMENT_SYSTEM_PC_URL", "")
    HR_SYSTEM_PC_URL: str = os.getenv("HR_SYSTEM_PC_URL", "")
    USER_SELF_SERVICE_PC_URL: str = os.getenv("USER_SELF_SERVICE_PC_URL", "")
    SOFTWARE_DOWNLOAD_PC_URL: str = os.getenv("SOFTWARE_DOWNLOAD_PC_URL", "")
    ELECTRONIC_REIMBURSEMENT_PC_URL: str = os.getenv("ELECTRONIC_REIMBURSEMENT_PC_URL", "")
    ADDRESS_BOOK_PC_URL: str = os.getenv("ADDRESS_BOOK_PC_URL", "")
    INFO_PUBLISH_PC_URL: str = os.getenv("INFO_PUBLISH_PC_URL", "")
    BRAND_LIBRARY_PC_URL: str = os.getenv("BRAND_LIBRARY_PC_URL", "")
    UNION_MANAGEMENT_PC_URL: str = os.getenv("UNION_MANAGEMENT_PC_URL", "")
    DUTY_REGISTRATION_PC_URL: str = os.getenv("DUTY_REGISTRATION_PC_URL", "")
    OUTGOING_REPORT_PC_URL: str = os.getenv("OUTGOING_REPORT_PC_URL", "")
    NEWS_REPUTATION_PC_URL: str = os.getenv("NEWS_REPUTATION_PC_URL", "")
    SUPERVISION_SYSTEM_PC_URL: str = os.getenv("SUPERVISION_SYSTEM_PC_URL", "")
    PERSONAL_BANKING_PC_URL: str = os.getenv("PERSONAL_BANKING_PC_URL", "")
    CCRM_PC_URL: str = os.getenv("CCRM_PC_URL", "")
    PCRM_PC_URL: str = os.getenv("PCRM_PC_URL", "")
    PERSONAL_LOAN_SYSTEM_PC_URL: str = os.getenv("PERSONAL_LOAN_SYSTEM_PC_URL", "")
    CASH_POSITION_BUDGET_PC_URL: str = os.getenv("CASH_POSITION_BUDGET_PC_URL", "")
    LIQUIDITY_RISK_PC_URL: str = os.getenv("LIQUIDITY_RISK_PC_URL", "")
    FUND_PRICING_PC_URL: str = os.getenv("FUND_PRICING_PC_URL", "")
    INTEREST_RATE_PRICING_PC_URL: str = os.getenv("INTEREST_RATE_PRICING_PC_URL", "")
    RISK_MANAGEMENT_PC_URL: str = os.getenv("RISK_MANAGEMENT_PC_URL", "")
    SILVER_CODE_SHARING_PC_URL: str = os.getenv("SILVER_CODE_SHARING_PC_URL", "")
    ENTERPRISE_CREDIT_PC_URL: str = os.getenv("ENTERPRISE_CREDIT_PC_URL", "")
    PBOC_CREDIT_PC_URL: str = os.getenv("PBOC_CREDIT_PC_URL", "")
    PHYSICAL_ASSETS_PC_URL: str = os.getenv("PHYSICAL_ASSETS_PC_URL", "")
    TERMINAL_CONTROL_PC_URL: str = os.getenv("TERMINAL_CONTROL_PC_URL", "")
    IT_SERVICE_DESK_PC_URL: str = os.getenv("IT_SERVICE_DESK_PC_URL", "")
    RWA_SYSTEM_PC_URL: str = os.getenv("RWA_SYSTEM_PC_URL", "")
    COMMERCIAL_BILL_SYSTEM_PC_URL: str = os.getenv("COMMERCIAL_BILL_SYSTEM_PC_URL", "")
    N3666_PC_URL: str = os.getenv("N3666_PC_URL", "")
    TIANJI_SYSTEM_PC_URL: str = os.getenv("TIANJI_SYSTEM_PC_URL", "")
    REPORT_CONVERSION_PC_URL: str = os.getenv("REPORT_CONVERSION_PC_URL", "")
    FCRM_SYSTEM_PC_URL: str = os.getenv("FCRM_SYSTEM_PC_URL", "")
    TIANYAN_SYSTEM_PC_URL: str = os.getenv("TIANYAN_SYSTEM_PC_URL", "")
    ASSET_PROTECTION_SYSTEM_PC_URL: str = os.getenv("ASSET_PROTECTION_SYSTEM_PC_URL", "")
    PUYIN_TRAINING_PC_URL: str = os.getenv("PUYIN_TRAINING_PC_URL", "")
    ONLINE_EXAM_PC_URL: str = os.getenv("ONLINE_EXAM_PC_URL", "")
    BOOK_QUERY_PC_URL: str = os.getenv("BOOK_QUERY_PC_URL", "")
    FOREIGN_BASE_RATE_PC_URL: str = os.getenv("FOREIGN_BASE_RATE_PC_URL", "")
    CORPORATE_BANKING_PC_URL: str = os.getenv("CORPORATE_BANKING_PC_URL", "")
    CORPORATE_BANKING_DEMO_PC_URL: str = os.getenv("CORPORATE_BANKING_DEMO_PC_URL", "")
    OFFSHORE_BANKING_DEMO_PC_URL: str = os.getenv("OFFSHORE_BANKING_DEMO_PC_URL", "")
    INSIGHT_PLATFORM_PC_URL: str = os.getenv("INSIGHT_PLATFORM_PC_URL", "")
    LOGISTICS_SYSTEM_PC_URL: str = os.getenv("LOGISTICS_SYSTEM_PC_URL", "")
    CYBER_SECURITY_PC_URL: str = os.getenv("CYBER_SECURITY_PC_URL", "")
    IP_WHITELIST_PC_URL: str = os.getenv("IP_WHITELIST_PC_URL", "")
    SECURITY_BASELINE_PC_URL: str = os.getenv("SECURITY_BASELINE_PC_URL", "")
    SECURITY_TOOLS_PC_URL: str = os.getenv("SECURITY_TOOLS_PC_URL", "")
    SECURITY_FORUM_PC_URL: str = os.getenv("SECURITY_FORUM_PC_URL", "")
    IP_BAN_QUERY_PC_URL: str = os.getenv("IP_BAN_QUERY_PC_URL", "")
    OPMS_PC_URL: str = os.getenv("OPMS_PC_URL", "")
    OKR_SYSTEM_PC_URL: str = os.getenv("OKR_SYSTEM_PC_URL", "")
    CUSTOMER_INSIGHT_PC_URL: str = os.getenv("CUSTOMER_INSIGHT_PC_URL", "")
    BUSINESS_PORTAL_PC_URL: str = os.getenv("BUSINESS_PORTAL_PC_URL", "")
    DATA_ORDER_SYSTEM_PC_URL: str = os.getenv("DATA_ORDER_SYSTEM_PC_URL", "")
    EVENT_BOOKING_PC_URL: str = os.getenv("EVENT_BOOKING_PC_URL", "")
    ZHIHUI_FINANCE_PC_URL: str = os.getenv("ZHIHUI_FINANCE_PC_URL", "")
    CORPORATE_PRODUCT_PC_URL: str = os.getenv("CORPORATE_PRODUCT_PC_URL", "")
    CONTRACT_SYSTEM_PC_URL: str = os.getenv("CONTRACT_SYSTEM_PC_URL", "")
    TECH_FINANCE_RADAR_PC_URL: str = os.getenv("TECH_FINANCE_RADAR_PC_URL", "")
    CX_SYSTEM_PC_URL: str = os.getenv("CX_SYSTEM_PC_URL", "")
    CONSUMER_PROTECTION_PC_URL: str = os.getenv("CONSUMER_PROTECTION_PC_URL", "")
    LETTER_SYSTEM_PC_URL: str = os.getenv("LETTER_SYSTEM_PC_URL", "")
    KAOPU_DEMO_PC_URL: str = os.getenv("KAOPU_DEMO_PC_URL", "")
    SMALL_LOAN_CENTER_PC_URL: str = os.getenv("SMALL_LOAN_CENTER_PC_URL", "")
    TRADE_FINANCE_PC_URL: str = os.getenv("TRADE_FINANCE_PC_URL", "")

    # 应用导航 URL 配置（xlsx 新增移动端）
    UITEST_URL: str = os.getenv("UITEST_URL", "")
    SMART_OPERATION_URL: str = os.getenv("SMART_OPERATION_URL", "")
    FLYING_CLOUD_URL: str = os.getenv("FLYING_CLOUD_URL", "")
    FLYING_CLOUD_PC_URL: str = os.getenv("FLYING_CLOUD_PC_URL", "")
    CLOUD_PRINT_URL: str = os.getenv("CLOUD_PRINT_URL", "")
    OPERATIONS_PORTAL_URL: str = os.getenv("OPERATIONS_PORTAL_URL", "")
    MOBILE_BI_URL: str = os.getenv("MOBILE_BI_URL", "")
    LEADER_PROJECT_URL: str = os.getenv("LEADER_PROJECT_URL", "")
    SH_BRANCH_TECH_URL: str = os.getenv("SH_BRANCH_TECH_URL", "")
    SMART_SCHEDULING_URL: str = os.getenv("SMART_SCHEDULING_URL", "")
    NANJING_BRANCH_URL: str = os.getenv("NANJING_BRANCH_URL", "")
    WEST_LAKE_REPORT_URL: str = os.getenv("WEST_LAKE_REPORT_URL", "")
    CUSTOMER_INSIGHT_URL: str = os.getenv("CUSTOMER_INSIGHT_URL", "")
    DL_BRANCH_QA_URL: str = os.getenv("DL_BRANCH_QA_URL", "")
    ROBOT_SHOP_URL: str = os.getenv("ROBOT_SHOP_URL", "")
    METRICS_MANAGEMENT_URL: str = os.getenv("METRICS_MANAGEMENT_URL", "")
    RETAIL_LOAN_PLATFORM_URL: str = os.getenv("RETAIL_LOAN_PLATFORM_URL", "")
    PUYUE_CORPORATE_URL: str = os.getenv("PUYUE_CORPORATE_URL", "")
    UNDERWRITING_BOOKING_URL: str = os.getenv("UNDERWRITING_BOOKING_URL", "")
    LZ_BRANCH_STRATEGY_URL: str = os.getenv("LZ_BRANCH_STRATEGY_URL", "")
    SURVEY_VOTE_URL: str = os.getenv("SURVEY_VOTE_URL", "")
    CONTRACT_MANAGEMENT_URL: str = os.getenv("CONTRACT_MANAGEMENT_URL", "")
    AUDIT_PLATFORM_M_URL: str = os.getenv("AUDIT_PLATFORM_M_URL", "")
    SH_BRANCH_ADMIN_URL: str = os.getenv("SH_BRANCH_ADMIN_URL", "")
    CHENGDU_BRANCH_URL: str = os.getenv("CHENGDU_BRANCH_URL", "")
    MIUSI_URL: str = os.getenv("MIUSI_URL", "")
    DATA_EXTRACTION_URL: str = os.getenv("DATA_EXTRACTION_URL", "")
    HQ_TECH_PARTY_URL: str = os.getenv("HQ_TECH_PARTY_URL", "")
    ADVISOR_URL: str = os.getenv("ADVISOR_URL", "")
    SMART_BILL_URL: str = os.getenv("SMART_BILL_URL", "")
    SH_BRANCH_IT_SERVICE_URL: str = os.getenv("SH_BRANCH_IT_SERVICE_URL", "")
    PUFA_CULTURE_URL: str = os.getenv("PUFA_CULTURE_URL", "")
    DIGITAL_HUMAN_URL: str = os.getenv("DIGITAL_HUMAN_URL", "")
    BRANCH_TECH_URL: str = os.getenv("BRANCH_TECH_URL", "")
    TEST_SERVICE_URL: str = os.getenv("TEST_SERVICE_URL", "")
    DIGITAL_PERSON_URL: str = os.getenv("DIGITAL_PERSON_URL", "")
    TEST_TEST_URL: str = os.getenv("TEST_TEST_URL", "")
    SH_BRANCH_TREND_URL: str = os.getenv("SH_BRANCH_TREND_URL", "")
    STRATEGIC_PLANNING_URL: str = os.getenv("STRATEGIC_PLANNING_URL", "")
    INTERNAL_ACCOUNT_URL: str = os.getenv("INTERNAL_ACCOUNT_URL", "")
    WEALTH_PRODUCT_URL: str = os.getenv("WEALTH_PRODUCT_URL", "")
    MANAGEMENT_CUBE_URL: str = os.getenv("MANAGEMENT_CUBE_URL", "")
    RETAIL_CREDIT_APPROVAL_URL: str = os.getenv("RETAIL_CREDIT_APPROVAL_URL", "")
    ARCHIVE_MANAGEMENT_URL: str = os.getenv("ARCHIVE_MANAGEMENT_URL", "")
    FINANCIAL_MARKET_URL: str = os.getenv("FINANCIAL_MARKET_URL", "")
    INVESTMENT_BANKING_URL: str = os.getenv("INVESTMENT_BANKING_URL", "")
    MOBILE_SECRETARY_URL: str = os.getenv("MOBILE_SECRETARY_URL", "")
    BEIJING_BRANCH_URL: str = os.getenv("BEIJING_BRANCH_URL", "")
    PUHUI_HOME_URL: str = os.getenv("PUHUI_HOME_URL", "")
    OPERATION_RESOURCE_URL: str = os.getenv("OPERATION_RESOURCE_URL", "")
    MY_CARD_URL: str = os.getenv("MY_CARD_URL", "")
    CARD_MANAGEMENT_URL: str = os.getenv("CARD_MANAGEMENT_URL", "")
    TRADE_SERVICE_URL: str = os.getenv("TRADE_SERVICE_URL", "")
    SHENYANG_BRANCH_URL: str = os.getenv("SHENYANG_BRANCH_URL", "")
    OCTOPUS_RECOMMEND_URL: str = os.getenv("OCTOPUS_RECOMMEND_URL", "")
    MODEL_WORKER_URL: str = os.getenv("MODEL_WORKER_URL", "")
    OPERATION_BRAIN_URL: str = os.getenv("OPERATION_BRAIN_URL", "")
    AUDIT_WORK_PLATFORM_URL: str = os.getenv("AUDIT_WORK_PLATFORM_URL", "")
    OPERATION_INTERNAL_URL: str = os.getenv("OPERATION_INTERNAL_URL", "")
    BILL_TRADING_URL: str = os.getenv("BILL_TRADING_URL", "")
    CBRC_REPORT_URL: str = os.getenv("CBRC_REPORT_URL", "")
    INVOICE_INFO_URL: str = os.getenv("INVOICE_INFO_URL", "")
    TRANSACTION_INTEGRATION_URL: str = os.getenv("TRANSACTION_INTEGRATION_URL", "")
    REPORT_INFO_URL: str = os.getenv("REPORT_INFO_URL", "")
    LOAN_BOOKING_URL: str = os.getenv("LOAN_BOOKING_URL", "")
    XIAOPU_SECRETARY_URL: str = os.getenv("XIAOPU_SECRETARY_URL", "")
    PERFORMANCE_MING_URL: str = os.getenv("PERFORMANCE_MING_URL", "")
    TRADING_WIZARD_URL: str = os.getenv("TRADING_WIZARD_URL", "")
    TALENT_PLATFORM_URL: str = os.getenv("TALENT_PLATFORM_URL", "")
    QUESTIONNAIRE_URL: str = os.getenv("QUESTIONNAIRE_URL", "")
    VOTE_URL: str = os.getenv("VOTE_URL", "")
    ENTERPRISE_DEMOCRACY_URL: str = os.getenv("ENTERPRISE_DEMOCRACY_URL", "")
    HAPPY_HOME_URL: str = os.getenv("HAPPY_HOME_URL", "")
    DOCUMENT_UPLOAD_URL: str = os.getenv("DOCUMENT_UPLOAD_URL", "")
    SMART_DINING_URL: str = os.getenv("SMART_DINING_URL", "")
    DEV_INTERNAL_URL: str = os.getenv("DEV_INTERNAL_URL", "")
    CLOUD_PROCESS_URL: str = os.getenv("CLOUD_PROCESS_URL", "")
    YINSHUI_LOAN_URL: str = os.getenv("YINSHUI_LOAN_URL", "")
    SIMPLE_OFFICE_URL: str = os.getenv("SIMPLE_OFFICE_URL", "")
    CARD_CENTER_TECH_URL: str = os.getenv("CARD_CENTER_TECH_URL", "")
    RETAIL_MARKETING_URL: str = os.getenv("RETAIL_MARKETING_URL", "")
    XIAOPU_SERVICE_URL: str = os.getenv("XIAOPU_SERVICE_URL", "")
    SH_BRANCH_TREASURY_URL: str = os.getenv("SH_BRANCH_TREASURY_URL", "")
    SUI_E_AN_URL: str = os.getenv("SUI_E_AN_URL", "")
    GROUP_TECH_URL: str = os.getenv("GROUP_TECH_URL", "")
    API_PLATFORM_URL: str = os.getenv("API_PLATFORM_URL", "")
    BOND_DISTRIBUTION_URL: str = os.getenv("BOND_DISTRIBUTION_URL", "")
    FOREIGN_POSITION_URL: str = os.getenv("FOREIGN_POSITION_URL", "")
    INVOICE_MAKING_URL: str = os.getenv("INVOICE_MAKING_URL", "")
    ECOSYSTEM_PLATFORM_URL: str = os.getenv("ECOSYSTEM_PLATFORM_URL", "")
    GOLD_MARKET_MONITOR_URL: str = os.getenv("GOLD_MARKET_MONITOR_URL", "")
    BEIKE_LBS_URL: str = os.getenv("BEIKE_LBS_URL", "")
    PRIVATE_BANKING_URL: str = os.getenv("PRIVATE_BANKING_URL", "")
    RETAIL_CREDIT_URL: str = os.getenv("RETAIL_CREDIT_URL", "")
    PUCHAIN_URL: str = os.getenv("PUCHAIN_URL", "")
    TIANYAN_LOOK_URL: str = os.getenv("TIANYAN_LOOK_URL", "")
    NEWS_CENTER_URL: str = os.getenv("NEWS_CENTER_URL", "")
    YIQIYING_URL: str = os.getenv("YIQIYING_URL", "")
    UNIFIED_AUTH_URL: str = os.getenv("UNIFIED_AUTH_URL", "")
    TY_BRANCH_SCORE_URL: str = os.getenv("TY_BRANCH_SCORE_URL", "")
    TECH_GOVERNANCE_URL: str = os.getenv("TECH_GOVERNANCE_URL", "")
    HISTORY_QUIZ_URL: str = os.getenv("HISTORY_QUIZ_URL", "")
    BRANCH_DIRECTORY_URL: str = os.getenv("BRANCH_DIRECTORY_URL", "")
    WORKBENCH_ADMIN_URL: str = os.getenv("WORKBENCH_ADMIN_URL", "")
    ZHENG_CALLPU_URL: str = os.getenv("ZHENG_CALLPU_URL", "")
    CREATIVE_PLANET_URL: str = os.getenv("CREATIVE_PLANET_URL", "")
    GENERAL_INFO_COLLECT_URL: str = os.getenv("GENERAL_INFO_COLLECT_URL", "")
    CREDIT_OPERATION_URL: str = os.getenv("CREDIT_OPERATION_URL", "")
    PAPERLESS_MEETING_URL: str = os.getenv("PAPERLESS_MEETING_URL", "")
    AI_XIAOBAO_URL: str = os.getenv("AI_XIAOBAO_URL", "")
    PUYIN_MAIL_URL: str = os.getenv("PUYIN_MAIL_URL", "")
    CARBON_FOOTPRINT_URL: str = os.getenv("CARBON_FOOTPRINT_URL", "")
    BUDGET_SYSTEM_URL: str = os.getenv("BUDGET_SYSTEM_URL", "")
    MESSAGE_MANAGEMENT_URL: str = os.getenv("MESSAGE_MANAGEMENT_URL", "")
    PUYIN_OA_URL: str = os.getenv("PUYIN_OA_URL", "")
    OTC_SYSTEM_URL: str = os.getenv("OTC_SYSTEM_URL", "")
    EMAIL_DR_TEST_URL: str = os.getenv("EMAIL_DR_TEST_URL", "")
    MEETING_VOTE_URL: str = os.getenv("MEETING_VOTE_URL", "")
    GREEN_WISDOM_URL: str = os.getenv("GREEN_WISDOM_URL", "")
    LEADER_SCHEDULE_URL: str = os.getenv("LEADER_SCHEDULE_URL", "")
    SMART_COLLATERAL_URL: str = os.getenv("SMART_COLLATERAL_URL", "")
    KAOPU_CUSTODY_URL: str = os.getenv("KAOPU_CUSTODY_URL", "")
    PUYUN_CARBON_URL: str = os.getenv("PUYUN_CARBON_URL", "")
    PERIODIC_REPORT_URL: str = os.getenv("PERIODIC_REPORT_URL", "")
    XIAMEN_BRANCH_URL: str = os.getenv("XIAMEN_BRANCH_URL", "")
    DIGITAL_TEST_URL: str = os.getenv("DIGITAL_TEST_URL", "")
    TODAY_TASK_URL: str = os.getenv("TODAY_TASK_URL", "")
    STAFF_HOTLINE_URL: str = os.getenv("STAFF_HOTLINE_URL", "")
    HR_PORTAL_NEW_URL: str = os.getenv("HR_PORTAL_NEW_URL", "")
    DIGITAL_INCLUSION_URL: str = os.getenv("DIGITAL_INCLUSION_URL", "")
    BANK_ENTERPRISE_URL: str = os.getenv("BANK_ENTERPRISE_URL", "")
    PUYIN_CALC_URL: str = os.getenv("PUYIN_CALC_URL", "")
    DIGITAL_OPERATION_URL: str = os.getenv("DIGITAL_OPERATION_URL", "")
    SHUTTLE_BUS_URL: str = os.getenv("SHUTTLE_BUS_URL", "")
    CENTER_PARKING_URL: str = os.getenv("CENTER_PARKING_URL", "")
    DIGITAL_SAILING_URL: str = os.getenv("DIGITAL_SAILING_URL", "")
    E_PROCUREMENT_URL: str = os.getenv("E_PROCUREMENT_URL", "")
    RESEARCH_STATION_URL: str = os.getenv("RESEARCH_STATION_URL", "")
    VISITOR_BOOKING_URL: str = os.getenv("VISITOR_BOOKING_URL", "")
    HK_BRANCH_URL: str = os.getenv("HK_BRANCH_URL", "")
    CALLPU_ASSISTANT_URL: str = os.getenv("CALLPU_ASSISTANT_URL", "")
    DISH_BROADCAST_URL: str = os.getenv("DISH_BROADCAST_URL", "")
    FILE_TRANSFER_URL: str = os.getenv("FILE_TRANSFER_URL", "")
    EMPLOYEE_CARE_URL: str = os.getenv("EMPLOYEE_CARE_URL", "")
    MEETING_RECEPTION_URL: str = os.getenv("MEETING_RECEPTION_URL", "")
    DIGITAL_PARTY_URL: str = os.getenv("DIGITAL_PARTY_URL", "")
    RELATED_TRANSACTION_URL: str = os.getenv("RELATED_TRANSACTION_URL", "")
    QUESTION_MANAGEMENT_URL: str = os.getenv("QUESTION_MANAGEMENT_URL", "")
    PERSONAL_INFO_PROTECTION_URL: str = os.getenv("PERSONAL_INFO_PROTECTION_URL", "")
    CALLPU_ASSISTANT_BETA_URL: str = os.getenv("CALLPU_ASSISTANT_BETA_URL", "")

    FILE_UPLOAD_URL: str = os.getenv("IMAGE_BASE64TOURL_URL","http://21.64.208.62:30566/common_file")
    GOOD_NEWS_CON_NUM: int = int(os.getenv("GOOD_NEWS_CON_NUM",5))
    # 日程日历配置地址http://21.64.208.62:30566/common_file
    #CalendarLinkOfMobile_URL: str =os.getenv("CalendarLinkOfMobile_URL", "")
    #CalendarLinkOfPC_URL: str  = os.getenv("CalendarLinkOfPC_URL", "")

    # 新日程查询接口地址
    ACCOUNT_URL:str=os.getenv("ACCOUNT_URL", "")
    CALENDAR_URL: str = os.getenv("CALENDAR_URL", "")
    NAME_URL: str = os.getenv("NAME_URL", "")
    CORP_ID: str = os.getenv("CORP_ID", "")

    #待办网关服务地址
    TODO_CREATE_URL: str = os.getenv("TODO_CREATE_URL", "")
    TODO_QUERY_URL: str = os.getenv("TODO_QUERY_URL", "")
    TODO_UPDATE_URL: str = os.getenv("TODO_UPDATE_URL", "")

    #组织信息查询接口地址
    ORG_INFO_API_BASE_URL: str = os.getenv("ORG_INFO_API_BASE_URL", "")
    SYSTEM_QUERY_SERVICE_ACTION: str = os.getenv("SYSTEM_QUERY_SERVICE_ACTION", "urn:/SysInfoIntfQry")
    SYSTEM_QUERY_API: str = os.getenv("SYSTEM_QUERY_API", "")
    SYSTEM_QUERY_SOURCE_ID: str = os.getenv("SYSTEM_QUERY_SOURCE_ID", "")
    SYSTEM_QUERY_CONSUMER_ID: str = os.getenv("SYSTEM_QUERY_CONSUMER_ID", "")

    # RPA管理服务地址
    RPA_LIST_URL: str = os.getenv("RPA_LIST_URL", "")
    RPA_EXEC_URL: str = os.getenv("RPA_EXEC_URL", "")
    RPA_STATUS_URL: str = os.getenv("RPA_STATUS_URL", "")

    # oss图片上传
    OSS_UPDATE_URL: str = os.getenv("OSS_UPDATE_URL", "")
    IMAGE_TXT_URL: str = os.getenv("IMAGE_TXT_URL","http://21.64.208.62:30566/common_file/file_url/default?bucket=icps-kf-bucket-ruliu-dev&key=ai%2Fa56be4d1885448368d1c58fa759b1e4d.txt&name=a56be4d1885448368d1c58fa759b1e4d.txt&orgName=headUrl_mapping.txt")
    ACTIVITY_AGENDA_IMAGE: str = os.getenv("ACTIVITY_AGENDA_IMAGE", "http://60.174.229.148:18087/common_file/file_url/ocr_assistent?bucket=icps-kf-bucket-ruliu-dev&key=ai%2F5d6ec1d587f44dc7ada4d40df8310d8f.png&name=5d6ec1d587f44dc7ada4d40df8310d8f.png")

settings = Settings()

logger.info(f"Settings: {Settings.model_fields.keys()}")
logger.info(f'APP PATH {APP_PATH}')
logger.debug(f'BASE PATH {BASE_PATH}')
logger.info(f"=" * 100)
