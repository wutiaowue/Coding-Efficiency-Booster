# 编码提效助手 · 后端服务镜像
#
# 用途：把 FastAPI 后端与前端静态页打包成单进程应用镜像，发布到 ghcr.io。
#
# 重要说明：
#   本项目设计为本地单进程运行，任务执行依赖宿主机 Docker 守护进程
#   （验证阶段需要启动测试容器）。容器内运行本镜像时，必须挂载
#   /var/run/docker.sock 才能执行代码修改任务的验证阶段；
#   只读审查任务不依赖 Docker。
#
# 构建：
#   docker build -t coding-efficiency-booster:0.1.0 .
#
# 运行：
#   docker run -p 8010:8010 \
#     -e DEEPSEEK_API_KEY=sk-xxx \
#     -v /var/run/docker.sock:/var/run/docker.sock \
#     -v $(pwd)/data:/app/backend/data \
#     coding-efficiency-booster:0.1.0

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# 运行期依赖：git 用于克隆仓库，curl 用于健康检查
RUN apt-get update \
    && apt-get install -y --no-install-recommends git curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先装依赖，利用镜像层缓存：仅当依赖清单变化时才重新安装
COPY backend/pyproject.toml backend/uv.lock* ./backend/
RUN pip install --no-cache-dir \
    "fastapi>=0.115.0,<1.0.0" \
    "uvicorn[standard]>=0.30.0,<1.0.0" \
    "pydantic>=2.7.0,<3.0.0" \
    "pydantic-settings>=2.3.0,<3.0.0" \
    "openai>=1.40.0,<2.0.0" \
    "docker>=7.1.0,<8.0.0" \
    "websockets>=13.0" \
    "sherpa-onnx>=1.10.0" \
    "pandas>=2.2.0,<4.0.0" \
    "openpyxl>=3.1.0,<4.0.0" \
    "python-calamine>=0.3.0,<1.0.0"

# 应用代码与前端静态页
COPY backend/app ./backend/app
COPY frontend ./frontend

# 数据与工作目录（运行时建议挂载持久化）
RUN mkdir -p /app/backend/data /app/backend/workspaces

WORKDIR /app/backend

EXPOSE 8010

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8010/api/v1/health || exit 1

# 容器内需监听 0.0.0.0 才能被端口映射访问；
# 项目自带的 python -m app 会强制校验回环地址，因此这里直接调用 uvicorn。
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010", "--workers", "1"]
