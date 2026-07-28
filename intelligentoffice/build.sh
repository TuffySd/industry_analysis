#!/usr/bin/env bash

BUILD_DIST="$PWD/build"

echo "Current Working Directory: $PWD"
echo "Build Directory: $BUILD_DIST"

rm -rf "$BUILD_DIST"
mkdir -p "$BUILD_DIST"
rm -rf app.zip

install_requirements() {
    echo "Python version:"
    python3 --version || true

    if ! command -v uv >/dev/null 2>&1; then
        echo "ERROR: uv not found. Please install uv first:"
        echo "  https://github.com/astral-sh/uv"
        exit 1
    fi

    echo "INFO: begin install requirements with uv..."

    uv export --format requirements-txt --no-hashes | uv pip install -r - --target "$BUILD_DIST"
    local res=$?
    echo "uv pip exit code: $res"

    if [ $res -ne 0 ]; then
        echo "ERROR: dependencies install failed"
        exit 1
    fi
}

install_requirements

echo "------------- build.sh packing at $(date +%Y/%m/%d\ %H:%M:%S) ------------"

curl https://faas.io.alibaba-inc.com/tools/pack.linux-amd64 -o /tmp/pack && chmod +x /tmp/pack
/tmp/pack > build-output

# 将依赖目录一并放入打包目录，便于运行时通过 PYTHONPATH 加载
mkdir -p .serverless/build
cp -r "$BUILD_DIST"/. .serverless/build/

# 压缩 built-functions 目录
cd .serverless
zip -rq ../app.zip *
cd ..

ZIP_SIZE=$(stat -c "%s" app.zip)

# 完成构建
echo "------------- build.sh end at $(date +%Y/%m/%d\ %H:%M:%S) ------------"
echo "Built app.zip size: ${ZIP_SIZE}"
