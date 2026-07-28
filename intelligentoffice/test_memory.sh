#!/bin/bash
# 记忆管理系统测试脚本

cd "$(dirname "$0")"

echo "🧪 运行记忆管理系统示例..."
echo ""

PYTHONPATH=/Users/chongshu/Documents/大模型/as-demo/backend \
  venv/bin/python -m src.intent.memory.examples

echo ""
echo "✅ 测试完成!"
