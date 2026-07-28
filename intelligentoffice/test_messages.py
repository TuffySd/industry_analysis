#!/usr/bin/env python3
"""
调试 messages 接口的便捷脚本
使用方法: uv run python test_messages.py

功能:
1. 自动创建测试用户并获取 token
2. 创建测试会话
3. 发送消息并查看流式响应
"""

import asyncio
import httpx
import json
import sys
import os

# 配置
BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:9000")
TEST_USERNAME = "test_debug_user"
TEST_PASSWORD = "test123456"
TEST_EMAIL = "test_debug@example.com"


class MessagesDebugger:
    def __init__(self):
        self.token: str = None
        self.user_id: str = None
        self.session_id: str = None
        
    async def register_or_login(self, client: httpx.AsyncClient) -> bool:
        """注册或登录获取 token"""
        # 尝试登录
        login_resp = await client.post(
            f"{BASE_URL}/api/auth/login",
            json={"username": TEST_USERNAME, "password": TEST_PASSWORD}
        )
        
        if login_resp.status_code == 200:
            data = login_resp.json()
            self.token = data["access_token"]
            self.user_id = data["user"]["id"]
            print(f"✅ 登录成功: {TEST_USERNAME}")
            return True
        
        # 登录失败，尝试注册
        print(f"⚠️ 登录失败，尝试注册新用户...")
        register_resp = await client.post(
            f"{BASE_URL}/api/auth/register",
            json={
                "username": TEST_USERNAME,
                "password": TEST_PASSWORD,
                "email": TEST_EMAIL
            }
        )
        
        if register_resp.status_code == 200:
            data = register_resp.json()
            self.token = data["access_token"]
            self.user_id = data["user"]["id"]
            print(f"✅ 注册成功: {TEST_USERNAME}")
            return True
        
        print(f"❌ 注册失败: {register_resp.text}")
        return False
    
    async def get_or_create_session(self, client: httpx.AsyncClient) -> bool:
        """获取或创建会话"""
        headers = {"Authorization": f"Bearer {self.token}"}
        
        # 列出现有会话
        list_resp = await client.get(f"{BASE_URL}/api/sessions", headers=headers)
        if list_resp.status_code == 200:
            sessions = list_resp.json()
            if sessions:
                self.session_id = sessions[0]["id"]
                print(f"✅ 使用现有会话: {self.session_id}")
                return True
        
        # 创建新会话
        create_resp = await client.post(
            f"{BASE_URL}/api/sessions",
            headers=headers,
            json={"title": "调试测试会话"}
        )
        
        if create_resp.status_code == 200:
            self.session_id = create_resp.json()["id"]
            print(f"✅ 创建新会话: {self.session_id}")
            return True
        
        print(f"❌ 创建会话失败: {create_resp.text}")
        return False
    
    async def list_messages(self, client: httpx.AsyncClient):
        """列出消息"""
        headers = {"Authorization": f"Bearer {self.token}"}
        
        resp = await client.get(
            f"{BASE_URL}/api/sessions/{self.session_id}/messages",
            headers=headers
        )
        
        if resp.status_code == 200:
            messages = resp.json()
            print(f"\n📋 当前会话消息 ({len(messages)} 条):")
            for msg in messages:
                content = msg["content"]
                if isinstance(content, list):
                    content = f"[多模态内容, {len(content)}项]"
                elif len(str(content)) > 100:
                    content = str(content)[:100] + "..."
                print(f"  [{msg['role']}] {content}")
        else:
            print(f"❌ 获取消息失败: {resp.text}")
    
    async def send_message(self, client: httpx.AsyncClient, content: str, backend: str = "agentscope-py"):
        """发送消息并流式接收响应"""
        headers = {"Authorization": f"Bearer {self.token}"}
        
        print(f"\n📤 发送消息: {content}")
        print(f"   Backend: {backend}")
        print("-" * 50)
        
        async with client.stream(
            "POST",
            f"{BASE_URL}/api/sessions/{self.session_id}/messages",
            headers=headers,
            json={"content": content, "backend": backend}
        ) as response:
            if response.status_code != 200:
                print(f"❌ 请求失败: {response.status_code}")
                async for chunk in response.aiter_text():
                    print(chunk)
                return
            
            print("📥 AI 响应:")
            async for chunk in response.aiter_text():
                # 解析 SSE 事件
                for line in chunk.split("\n"):
                    if line.startswith("data: "):
                        try:
                            event = json.loads(line[6:])
                            event_type = event.get("type", "")
                            
                            if event_type == "TEXT_MESSAGE_CONTENT":
                                print(event.get("delta", ""), end="", flush=True)
                            elif event_type == "TOOL_CALL_START":
                                print(f"\n🔧 [工具调用] {event.get('toolCallName', '')}")
                            elif event_type == "TOOL_CALL_RESULT":
                                result = event.get("content", "")
                                if len(result) > 200:
                                    result = result[:200] + "..."
                                print(f"   结果: {result}")
                            elif event_type == "RUN_ERROR":
                                print(f"\n❌ 错误: {event.get('message', '')}")
                            elif event_type == "RUN_FINISHED":
                                print("\n✅ 完成")
                        except json.JSONDecodeError:
                            pass
            print()
    
    async def debug_flow(self):
        """完整调试流程"""
        print("=" * 60)
        print("🔧 Messages API 调试工具")
        print("=" * 60)
        
        async with httpx.AsyncClient(timeout=120.0) as client:
            # 1. 认证
            if not await self.register_or_login(client):
                return
            
            # 2. 会话
            if not await self.get_or_create_session(client):
                return
            
            # 3. 列出消息
            await self.list_messages(client)
            
            # 4. 发送测试消息
            test_messages = [
                "你好，请介绍一下你自己",
                # "今天天气怎么样？",
                # "帮我分析一下平安银行的股票",
            ]
            
            for msg in test_messages:
                await self.send_message(client, msg, backend="agentscope-py")
                await asyncio.sleep(1)  # 短暂等待
            
            # 5. 再次列出消息
            await self.list_messages(client)


async def quick_test():
    """快速测试单条消息"""
    debugger = MessagesDebugger()
    await debugger.debug_flow()


async def interactive_mode():
    """交互模式"""
    debugger = MessagesDebugger()
    
    async with httpx.AsyncClient(timeout=120.0) as client:
        if not await debugger.register_or_login(client):
            return
        if not await debugger.get_or_create_session(client):
            return
        
        print("\n💬 交互模式 (输入 'quit' 退出, 'list' 查看消息)")
        while True:
            try:
                user_input = input("\n你: ").strip()
                if not user_input:
                    continue
                if user_input.lower() == 'quit':
                    break
                if user_input.lower() == 'list':
                    await debugger.list_messages(client)
                    continue
                
                await debugger.send_message(client, user_input)
            except KeyboardInterrupt:
                break
        
        print("\n👋 退出交互模式")


if __name__ == "__main__":
    # 检查服务器是否运行
    print(f"连接服务器: {BASE_URL}")
    
    if len(sys.argv) > 1 and sys.argv[1] == "-i":
        # 交互模式
        asyncio.run(interactive_mode())
    else:
        # 快速测试
        asyncio.run(quick_test())
