# ============================================================
# Stage 1: Builder - 安装依赖并构建 wheel 包
# ============================================================
FROM python:3.12-slim AS builder

# 设置工作目录
WORKDIR /app

# 替换为阿里云 apt 镜像源，加速国内构建
RUN sed -i 's/deb.debian.org/mirrors.aliyun.com/g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libffi-dev \
    libssl-dev \
    && rm -rf /var/lib/apt/lists/*

# 安装 uv（快速 Python 包管理器）
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# 配置 uv 使用清华 PyPI 镜像源
ENV UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

# 先复制依赖描述文件，利用 Docker 层缓存
COPY pyproject.toml uv.lock ./

# 安装生产依赖到 /app/.venv
RUN uv sync --frozen --no-dev --no-install-project

# ============================================================
# Stage 2: Runtime - 精简运行镜像
# ============================================================
FROM python:3.12-slim AS runtime

# 设置环境变量
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PATH="/app/.venv/bin:$PATH" \
    PORT=9000

# 创建非 root 用户，提升安全性
RUN groupadd --gid 1001 appgroup && \
    useradd --uid 1001 --gid appgroup --shell /bin/bash --create-home appuser

WORKDIR /app

# 从 builder 阶段复制虚拟环境
COPY --from=builder /app/.venv /app/.venv

# 复制应用代码
COPY src/ ./src/
COPY server.py ./

# 设置目录权限
RUN chown -R appuser:appgroup /app

# 切换到非 root 用户
USER appuser

# 暴露服务端口
EXPOSE 9000

# 健康检查
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:${PORT}/health')" || exit 1

# 启动命令
CMD ["python", "server.py"]
