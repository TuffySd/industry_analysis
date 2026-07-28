# MCP 配置说明

本目录存放 MCP (Model Context Protocol) 服务的配置文件。

## 配置文件格式

每个 MCP 服务的配置文件都是一个 JSON 文件，格式如下：

### 1. DashScope MCP 服务（使用静态 API Key）

```json
{
  "mcpServers": {
    "WebSearch": {
      "type": "streamableHttp",
      "description": "基于通义实验室提供的联网搜索能力",
      "isActive": true,
      "name": "阿里云百炼_联网搜索",
      "baseUrl": "https://dashscope.aliyuncs.com/api/v1/mcps/WebSearch/sse",
      "headers": {
        "Authorization": "Bearer ${DASHSCOPE_API_KEY}"
      }
    }
  }
}
```

### 2. 内网 MCP 服务（使用 OAuth2 动态 Token）

```json
{
  "mcpServers": {
    "InternalMCP": {
      "type": "streamableHttp",
      "description": "内网 MCP 服务，使用 OAuth2 token 认证",
      "isActive": true,
      "name": "内网 MCP 工具集",
      "baseUrl": "http://10.15.108.126:xxxx/mcp",
      "auth": {
        "type": "oauth2",
        "tokenManagerName": "internal_mcp",
        "clientId": "${INTERNAL_MCP_CLIENT_ID}",
        "clientSecret": "${INTERNAL_MCP_CLIENT_SECRET}",
        "tokenUrl": "http://10.15.108.126:5626/oauth2/token"
      },
      "headers": {}
    }
  }
}
```

## 配置字段说明

### 通用字段

- `type`: 传输类型
  - `"sse"`: Server-Sent Events（已弃用，Python 3.14+ 有兼容性问题）
  - `"streamableHttp"`: HTTP Streaming（推荐）

- `description`: MCP 服务描述

- `isActive`: 是否启用该服务
  - `true`: 启用
  - `false`: 禁用

- `name`: MCP 服务显示名称

- `baseUrl`: MCP 服务接口地址
  - 对于 `streamableHttp` 类型，如果 URL 以 `/sse` 结尾，系统会自动替换为 `/mcp`

### 认证配置（auth 字段）

#### 静态认证（无需 auth 字段）

直接在 `headers` 中配置静态 token：

```json
"headers": {
  "Authorization": "Bearer ${DASHSCOPE_API_KEY}"
}
```

环境变量 `${DASHSCOPE_API_KEY}` 会在运行时自动替换。

#### OAuth2 动态认证（需要 auth 字段）

```json
"auth": {
  "type": "oauth2",
  "tokenManagerName": "internal_mcp",
  "clientId": "${INTERNAL_MCP_CLIENT_ID}",
  "clientSecret": "${INTERNAL_MCP_CLIENT_SECRET}",
  "tokenUrl": "http://10.15.108.126:5626/oauth2/token"
}
```

- `type`: 认证类型，必须为 `"oauth2"`
- `tokenManagerName`: Token 管理器名称（用于区分不同的 MCP 服务，相同名称会共享token）
- `clientId`: OAuth2 客户端 ID
- `clientSecret`: OAuth2 客户端密钥
- `tokenUrl`: Token 获取接口地址（可选，默认为测试环境地址）

**OAuth2 认证流程：**

1. 应用启动时，自动向 `tokenUrl` 发起请求获取 access_token
2. Token 管理器在后台每分钟检查 token 是否即将过期
3. 过期前 5 分钟自动刷新 token
4. MCP 调用时自动在请求头中添加最新的 `Authorization: Bearer {token}`

## Token 刷新机制

### 自动刷新

- 后台定时任务每 60 秒检查一次 token 状态
- 当 token 剩余有效期 < 5 分钟时，自动刷新
- 刷新失败会在 30 秒后重试

### Token 存储

- Token 存储在内存中，不持久化
- 应用重启后会重新获取

### 多服务共享 Token

如果多个 MCP 服务使用相同的 `clientId` 和 `clientSecret`，可以设置相同的 `tokenManagerName` 来共享 token：

```json
// MCP 服务 A
{
  "auth": {
    "tokenManagerName": "shared_token",
    "clientId": "${INTERNAL_MCP_CLIENT_ID}",
    "clientSecret": "${INTERNAL_MCP_CLIENT_SECRET}"
  }
}

// MCP 服务 B
{
  "auth": {
    "tokenManagerName": "shared_token",  // 相同的名称
    "clientId": "${INTERNAL_MCP_CLIENT_ID}",
    "clientSecret": "${INTERNAL_MCP_CLIENT_SECRET}"
  }
}
```

## 配置示例

本目录包含以下配置文件：

- `web_search.json`: 阿里云百炼联网搜索服务（streamableHttp，DashScope API Key）
- `market_data.json`: 阿里云百炼市场数据服务（streamableHttp，DashScope API Key）
- `internal_mcp.json`: 内网 MCP 服务示例（OAuth2 动态 token）

## 添加新的 MCP 服务

1. 在本目录创建新的 JSON 配置文件（例如 `my_mcp.json`）
2. 按照上述格式填写配置
3. 重启应用，系统会自动加载并注册新的 MCP 服务

## 故障排查

### MCP 服务注册失败

查看启动日志：

```
✗ Failed to register MCP client 'XXX': ...
```

常见原因：

1. `baseUrl` 配置错误
2. 认证信息错误（clientId、clientSecret、API Key）
3. 网络连接问题
4. OAuth2 token 获取失败

### Token 刷新失败

查看日志：

```
✗ Token 自动刷新失败: ...
```

常见原因：

1. `tokenUrl` 不可访问
2. `clientId` 或 `clientSecret` 错误
3. OAuth2 服务返回错误

解决方法：

1. 检查网络连接
2. 验证 OAuth2 认证信息
3. 联系 OAuth2 服务管理员确认权限

## 环境配置

确保在 `.env` 文件中配置必要的环境变量：

```bash
# DashScope API Key（用于阿里云百炼服务）
DASHSCOPE_API_KEY=sk-xxxxx

# 其他配置...
```
