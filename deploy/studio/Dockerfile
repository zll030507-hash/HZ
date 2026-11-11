# 魔搭创空间（Docker 类型）部署镜像。由 scripts/deploy/make_studio_bundle.py 复制到部署包根目录使用，不在本仓库根目录构建。
# 部署包里前端已打包好（backend/app/static），镜像里不需要 Node.js。
# 基础镜像拉取失败时，在创空间构建参数里把 BASE_IMAGE 换成可访问的 Python 3.14 镜像（见 docs/deploy-studio.md）。
ARG BASE_IMAGE=python:3.14-slim
FROM ${BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ \
    PIP_TRUSTED_HOST=mirrors.aliyun.com \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

COPY backend backend
COPY data data
# 数据库、上传文件写在 /app/data 下（容器重启后恢复为演示数据）；平台可能用非 root 用户运行，放开写权限
RUN chmod -R a+rwX /app/data

WORKDIR /app/backend
EXPOSE 7860
# 密钥（DASHSCOPE_API_KEY、ADMIN_KEY）在创空间设置的环境变量里填写，不写进镜像
CMD ["sh", "-c", "python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers --forwarded-allow-ips '*'"]
