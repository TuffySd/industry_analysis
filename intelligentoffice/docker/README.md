# Docker 部署说明

## 目录结构

```
docker/
├── Dockerfile          # 镜像构建规则（多阶段构建）
├── docker-compose.yml  # 容器编排配置
├── .dockerignore       # 构建上下文过滤规则
├── .env                # 环境变量配置（含真实密码，不提交 Git）
└── README.md           # 本文件
```

> **注意**：所有命令均在工程根目录（`backend/`）下执行，不要 cd 进 `docker/` 目录执行构建。

---

## 一、环境变量配置（重要，先看这里）

### .env 文件说明

`docker/.env` 是服务运行的配置文件，包含数据库地址、密码、API Key 等敏感信息。

**工作原理：**

```
docker/.env 文件
      ↓  docker compose 启动时读取
容器内环境变量
      ↓  Python 代码通过 os.getenv() 读取
应用拿到真实配置（数据库地址、密码等）
```

**配置文件内容说明：**

```bash
# 服务配置
PORT=9000                          # 服务监听端口，保持 9000 不变
SECRET_KEY=<随机字符串>             # JWT 签名密钥，生产环境必须修改

# MySQL 数据库
MYSQL_HOST=<数据库地址>             # 如：rm-xxx.mysql.rds.aliyuncs.com
MYSQL_PORT=3306
MYSQL_DATABASE=agentscope
MYSQL_USER=root
MYSQL_PASSWORD=<数据库密码>

# Redis
REDIS_HOST=<Redis地址>             # 如：r-xxx.redis.rds.aliyuncs.com
REDIS_PORT=6379
REDIS_PASSWORD=<Redis密码>
REDIS_DB=0

# PostgreSQL（长期记忆功能）
MEMORY_DATABASE_URL=postgresql+asyncpg://用户:密码@地址:5432/数据库名

# LLM 大模型
LLM_PROVIDER=dashscope             # 可选：dashscope / openai / ollama
DASHSCOPE_API_KEY=<你的 API Key>   # 阿里云 DashScope Key
DASHSCOPE_MODEL=qwen3.5-plus

# CORS 跨域（前端域名，多个用逗号分隔）
CORS_ORIGINS=http://你的前端域名,http://localhost:5173
```

**生成强随机 SECRET_KEY：**

```bash
openssl rand -hex 32
```

**安全注意事项：**
- `.env` 文件权限设为 `600`：`chmod 600 docker/.env`
- `.env` 文件不要提交到 Git（已在 `.gitignore` 中排除）
- 不同环境（开发/生产）使用不同的 `.env` 文件

---

## 二、部署步骤

### Step 1：配置 .env

按照上方「环境变量配置说明」填写所有真实值，保存后设置权限：

```bash
chmod 600 docker/.env
```

### Step 2：配置 Docker 国内镜像源（首次执行一次），已具备镜像条件无需执行此步骤

```bash
mkdir -p /etc/docker
cat > /etc/docker/daemon.json << 'EOF'
{
  "registry-mirrors": [
    "https://docker.mirrors.ustc.edu.cn",
    "https://hub-mirror.c.163.com",
    "https://mirror.baidubce.com"
  ]
}
EOF

systemctl restart docker
```

### Step 3：构建镜像

```bash
# 在工程根目录执行（-f 指定 Dockerfile 位置，. 是构建上下文）
cd /opt/chatbot
docker build -f docker/Dockerfile -t chatbot-backend:1.0.0 .
```

首次构建约需 **3~5 分钟**（需要拉取基础镜像 + 安装依赖）。

### Step 4：启动服务

```bash
cd /opt/chatbot/docker
mkdir -p logs
docker compose up -d

# 查看启动状态（约等 15 秒后执行）
docker compose ps

# 查看启动日志
docker compose logs -f
```

### Step 5：验证服务

```bash
curl http://localhost:9000/health
```

---