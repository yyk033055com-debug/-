# API 接口文档：AI-Test Pilot

## 1. 文档说明

| 项 | 内容 |
|----|------|
| **版本** | v1.2 |
| **最后更新** | 2026-05-19 |
| **相关文档** | [需求规格说明书](./01-需求规格说明书.md) · [架构设计](./02-架构设计.md) · [数据库设计](./04-数据库设计.md) |

本文档描述 **当前后端已实现** 的 HTTP API。交互式文档以 FastAPI 自动生成为准：

- Swagger UI：`http://localhost:8000/docs`
- ReDoc：`http://localhost:8000/redoc`

---

## 2. 通用约定

### 2.1 Base URL

| 环境 | Base URL |
|------|----------|
| 本地开发 | `http://localhost:8000` |
| 生产演示 | `http://<服务器IP或域名>:8000` |

> API 路径**无** `/api/v1` 版本前缀，与 [01-需求规格说明书 §6](./01-需求规格说明书.md) 一致。

### 2.2 请求头

| Header | 值 | 说明 |
|--------|-----|------|
| `Content-Type` | `application/json` | POST / PUT 请求体均为 JSON |
| `Accept` | `application/json` | 建议 |

**认证**：当前版本无登录态，所有接口对同域/跨域开放（CORS `*`）。`DEEPSEEK_API_KEY` 仅在后端使用，客户端不得传递。

### 2.3 响应风格

成功时直接返回 **业务 JSON 对象或数组**（无统一 `{ code, message, data }` 包装）。

失败时由 FastAPI 返回标准 HTTP 错误，常见形态：

```json
{
  "detail": "错误描述字符串"
}
```

校验失败时 `detail` 可能为字段级数组：

```json
{
  "detail": [
    {
      "type": "string_too_short",
      "loc": ["body", "title"],
      "msg": "String should have at least 1 character",
      "input": ""
    }
  ]
}
```

### 2.4 HTTP 状态码

| 状态码 | 含义 | 典型场景 |
|--------|------|----------|
| 200 | 成功 | GET、POST（非创建）、PUT |
| 201 | 已创建 | `POST /api/bugs` |
| 204 | 无内容 | `DELETE /api/bugs/{id}` |
| 404 | 资源不存在 | Bug ID 不存在、`index.html` 缺失 |
| 422 | 参数校验失败 | Pydantic 校验不通过 |
| 500 | 服务端错误 | AI 调用失败、执行器异常等 |

### 2.5 执行状态枚举（`status`）

接口测试、UI 测试的执行结果字段统一使用以下字符串（来自 `app/services/executor.py`）：

| 值 | 说明 |
|----|------|
| `passed` | 子进程退出码为 0（pytest 通过或 Playwright 脚本正常结束） |
| `failed` | 子进程非 0 退出（断言失败等） |
| `timeout` | 超过 30 秒未结束 |
| `error` | 命令不存在或其它执行异常 |

---

## 3. 路由总览

| 方法 | 路径 | 说明 | 状态 |
|------|------|------|------|
| GET | `/` | 前端 SPA（`static/index.html`） | ✅ |
| GET | `/static/**` | 静态资源（含截图） | ✅ |
| POST | `/api/generate` | 接口测试 · AI 生成脚本 | ✅ |
| POST | `/api/execute` | 接口测试 · 执行并落库 | ✅ |
| POST | `/api/ui/generate` | UI 测试 · AI 生成脚本 | ✅ |
| POST | `/api/ui/execute` | UI 测试 · 执行并落库 | ✅ |
| GET | `/api/bugs` | Bug 列表 | ✅ |
| POST | `/api/bugs` | 创建 Bug | ✅ |
| PUT | `/api/bugs/{bug_id}` | 更新 Bug | ✅ |
| DELETE | `/api/bugs/{bug_id}` | 删除 Bug | ✅ |
| POST | `/api/bugs/analyze` | 根据失败日志 AI 生成标题/描述 | ✅ |
| GET | `/api/{module}/placeholder` | 预留模块占位（8 个） | ✅ |
| POST | `/api/analyze_failure` | 智能失败分析 | 📋 规划中 |

**预留模块 `{module}` 取值：**

`performance` · `security` · `data-factory` · `reports` · `case-library` · `environments` · `scheduler` · `mobile`

---

## 4. 接口测试

实现文件：`app/api/api_test.py`  
路由前缀：`/api`

### 4.1 生成测试脚本

```
POST /api/generate
```

根据自然语言描述调用 DeepSeek，生成 **Pytest + Requests** 风格的 Python 测试代码。

**请求体**

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `input_text` | string | 是 | 自然语言测试需求（建议 ≤ 2000 字符） |

**请求示例**

```json
{
  "input_text": "测试 GitHub 用户 API：用户 octocat 返回 200 且 body 含 login 字段；不存在用户返回 404"
}
```

**成功响应** `200 OK`

| 字段 | 类型 | 说明 |
|------|------|------|
| `code` | string | AI 生成的完整 Python 代码（可能含 markdown 代码块，前端需剥离） |

**响应示例**

```json
{
  "code": "import requests\nimport pytest\n\nBASE = \"https://api.github.com\"\n\n..."
}
```

**说明**

- 需求文档中的 `test_cases_json` 字段 **当前未返回**，仅返回 `code`。
- 生成过程 **不写入数据库**；落库发生在执行接口。

**错误示例** `500`

```json
{
  "detail": "DEEPSEEK_API_KEY environment variable not set"
}
```

---

### 4.2 执行测试脚本

```
POST /api/execute
```

将用户确认后的代码写入临时文件，通过 `pytest` 执行（超时 30 秒），并将结果写入表 `api_test_executions`。

**请求体**

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `code` | string | 是 | 待执行的 Python / Pytest 代码全文 |
| `input_text` | string | 否 | 原始自然语言需求；缺省为 `"(execute only)"` |

**请求示例**

```json
{
  "code": "import requests\n\ndef test_octocat():\n    r = requests.get('https://api.github.com/users/octocat')\n    assert r.status_code == 200\n    assert 'login' in r.json()\n",
  "input_text": "测试 GitHub 用户 octocat"
}
```

**成功响应** `200 OK`

| 字段 | 类型 | 说明 |
|------|------|------|
| `status` | string | `passed` \| `failed` \| `timeout` \| `error` |
| `log` | string | pytest 标准输出 + 标准错误合并文本 |
| `execution_id` | integer | 本次记录在 `api_test_executions.id` |

**响应示例**

```json
{
  "status": "passed",
  "log": "============================= test session starts ==============================\n...\n============================== 1 passed in 0.85s ===============================\n",
  "execution_id": 12
}
```

**与需求差异**

- 需求 §6.1 请求体含 `test_type: "api"`，**当前实现不需要**该字段（由路由区分测试类型）。

---

### 4.3 智能失败分析（规划中）

```
POST /api/analyze_failure
```

> **尚未实现 HTTP 路由**；`app/services/deepseek_service.analyze_failure` 已就绪，计划按需求补充。

**计划请求体**

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `log` | string | 是 | 执行日志 |
| `code` | string | 是 | 被执行的脚本 |

**计划响应**

```json
{
  "analysis": "失败原因：状态码断言期望 404 实际 200。建议：检查用户名是否存在..."
}
```

可选：将 `analysis` 回写 `api_test_executions.ai_analysis`。

---

## 5. UI 测试

实现文件：`app/api/ui_test.py`  
路由前缀：`/api/ui`

### 5.1 生成 UI 测试脚本

```
POST /api/ui/generate
```

根据自然语言生成 **Playwright（Python 同步 API）** 脚本。

**请求体**

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `input_text` | string | 是 | Web 操作流程描述 |

**请求示例**

```json
{
  "input_text": "打开 https://example.com，验证页面标题包含 Example"
}
```

**成功响应** `200 OK`

```json
{
  "code": "from playwright.sync_api import sync_playwright\n\n..."
}
```

---

### 5.2 执行 UI 测试脚本

```
POST /api/ui/execute
```

在临时目录执行脚本（`python script.py`，超时 30 秒）。若脚本生成 `failure_screenshot.png` 或 `screenshot.png`，复制到 `static/screenshots/` 并返回可访问 URL。

**请求体**

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `code` | string | 是 | Playwright Python 脚本全文 |
| `input_text` | string | 否 | 原始描述；缺省为 `"(execute only)"` |

**成功响应** `200 OK`

| 字段 | 类型 | 说明 |
|------|------|------|
| `status` | string | 同 §2.5 |
| `log` | string | 脚本 stdout + stderr |
| `screenshot_url` | string \| null | 如 `/static/screenshots/run_a1b2c3....png`；无截图时为 `null` |
| `execution_id` | integer | `ui_test_executions.id` |

**响应示例**

```json
{
  "status": "passed",
  "log": "Test passed.\n",
  "screenshot_url": "/static/screenshots/run_f3e2d1c0b9a8.png",
  "execution_id": 7
}
```

**截图访问**

浏览器直接请求完整 URL，例如：

```
GET http://localhost:8000/static/screenshots/run_f3e2d1c0b9a8.png
```

---

## 6. Bug 管理

实现文件：`app/api/bugs.py`  
路由前缀：`/api`

### 6.1 Bug 列表

```
GET /api/bugs
```

按 `created_at` **降序**返回全部 Bug。

**成功响应** `200 OK` — JSON 数组

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | integer | 主键 |
| `title` | string | 标题，最长 200 字符 |
| `description` | string \| null | 描述 |
| `severity` | string | 小写：`low` \| `medium` \| `high` |
| `status` | string | 如 `open`、`in progress`、`closed`（创建时默认 `open`） |
| `related_test_type` | string \| null | 如 `api`、`ui` |
| `related_test_id` | integer \| null | 关联执行记录 ID |
| `ai_suggestion` | string \| null | AI 修复建议（手动或后续接口写入） |
| `created_at` | string (datetime) | UTC 时间 |
| `updated_at` | string (datetime) | UTC 时间 |

**响应示例**

```json
[
  {
    "id": 1,
    "title": "GitHub 用户接口断言失败",
    "description": "期望 404 实际返回 200，用户 fake_user_999 仍存在。",
    "severity": "high",
    "status": "open",
    "related_test_type": "api",
    "related_test_id": 12,
    "ai_suggestion": null,
    "created_at": "2026-05-19T08:30:00",
    "updated_at": "2026-05-19T08:30:00"
  }
]
```

---

### 6.2 创建 Bug

```
POST /api/bugs
```

**请求体**

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `title` | string | 是 | 1–200 字符 |
| `description` | string | 否 | 详细描述 |
| `severity` | string | 否 | `low` / `medium` / `high`（大小写不敏感），默认 `medium` |
| `status` | string | 否 | 默认 `open` |
| `related_test_type` | string | 否 | `api` / `ui` 等 |
| `related_test_id` | integer | 否 | 关联执行 ID |
| `ai_suggestion` | string | 否 | 预填的 AI 建议 |

**请求示例**

```json
{
  "title": "登录接口错误密码未返回 401",
  "description": "POST /login 使用错误密码时返回 200，缺少鉴权失败处理。",
  "severity": "high",
  "status": "open",
  "related_test_type": "api",
  "related_test_id": 12
}
```

**成功响应** `201 Created` — 单条 Bug 对象（字段同 §6.1）

---

### 6.3 更新 Bug

```
PUT /api/bugs/{bug_id}
```

**路径参数**

| 参数 | 类型 | 说明 |
|------|------|------|
| `bug_id` | integer | Bug 主键 |

**请求体**（均为可选，仅提交需要修改的字段）

| 字段 | 类型 | 说明 |
|------|------|------|
| `title` | string | 1–200 字符 |
| `description` | string | |
| `severity` | string | `low` / `medium` / `high` |
| `status` | string | 如改为 `closed` |
| `related_test_type` | string | |
| `related_test_id` | integer | |
| `ai_suggestion` | string | |

**请求示例**

```json
{
  "status": "closed",
  "ai_suggestion": "在后端登录接口增加密码校验，错误时返回 401 及统一错误码。"
}
```

**成功响应** `200 OK` — 更新后的 Bug 对象

**错误** `404`

```json
{
  "detail": "Bug 99 not found"
}
```

---

### 6.4 删除 Bug

```
DELETE /api/bugs/{bug_id}
```

**成功响应** `204 No Content`（无响应体）

**错误** `404` — 同 §6.3

---

### 6.5 AI 生成 Bug 摘要

```
POST /api/bugs/analyze
```

根据测试失败日志调用 DeepSeek，生成建议的 Bug 标题与描述（**不自动入库**，由前端填入创建表单）。

**请求体**

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `failure_log` | string | 是 | 失败时的 pytest / Playwright 输出，至少 1 字符 |

**请求示例**

```json
{
  "failure_log": "FAILED test_octocat - assert 404 == 200\nE   assert 404 == 200\n..."
}
```

**成功响应** `200 OK`

| 字段 | 类型 | 说明 |
|------|------|------|
| `title` | string | 建议标题 |
| `description` | string | 建议描述 |

**响应示例**

```json
{
  "title": "GitHub 不存在用户接口未返回 404",
  "description": "用例期望不存在用户返回 404，实际得到 200。可能 mock 数据或 API 行为变更，需核对测试数据与接口契约。"
}
```

**说明**：若模型未返回合法 JSON，服务会降级为 `title: "测试失败"`、`description` 为原始模型输出。

---

## 7. 需求文档（用例库）

实现文件：`app/api/requirements.py`  
设计说明：[08-用例库与需求导入设计](./08-用例库与需求导入设计.md)

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/requirements/upload` | 上传文档（`multipart/form-data`，字段 `file`） |
| GET | `/api/requirements` | 列表，`page`、`page_size` |
| GET | `/api/requirements/{id}` | 详情 |
| POST | `/api/requirements/{id}/parse` | 触发 AI 解析（后台任务，`202`） |
| GET | `/api/requirements/{id}/parse-status` | 解析状态轮询 |
| PUT | `/api/requirements/{id}/parsed-content` | 人工编辑结构化 JSON |
| POST | `/api/requirements/{id}/confirm` | `pending_review` → `parsed` |
| POST | `/api/requirements/{id}/generate-cases` | 生成用例入库（仅 `parsed`） |
| GET | `/api/requirements/{id}/coverage` | 需求覆盖度统计 |

**上传限制**：扩展名 `md` / `docx` / `pdf` / `xlsx`，单文件 ≤ 10MB。

**`parse_status`**：`uploaded` → `parsing` → `pending_review` → `parsed`（或 `failed`）。

---

## 8. 测试用例库

实现文件：`app/api/test_cases.py`

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/test-cases` | 列表：`page`、`page_size`、`test_type`、`status`、`requirement_id`、`q` |
| POST | `/api/test-cases` | 创建用例 |
| GET | `/api/test-cases/export?format=json` | 导出 JSON |
| POST | `/api/test-cases/import` | 导入 JSON（body: `{ "cases": [...] }`） |
| POST | `/api/test-cases/batch` | 批量 `create` / `delete` / `update_status` |
| GET | `/api/test-cases/{id}` | 详情 |
| PUT | `/api/test-cases/{id}` | 更新（自动版本快照） |
| DELETE | `/api/test-cases/{id}` | 删除 |
| GET | `/api/test-cases/{id}/versions` | 版本历史 |
| POST | `/api/test-cases/{id}/restore/{version}` | 回滚 |
| POST | `/api/test-cases/{id}/generate-script` | 调用 DeepSeek 生成脚本 |
| POST | `/api/test-cases/{id}/execute` | 执行脚本并写入执行表 |
| POST | `/api/test-cases/{id}/review` | AI 评审（写 `review_score`） |
| POST | `/api/test-cases/{id}/optimize` | AI 优化建议（不自动改库） |

**闭环**：`generate-script` → `execute` 复用 `deepseek_service` 与 `executor`；执行结果写入 `api_test_executions` 或 `ui_test_executions`，并回写用例的 `last_execution_*`。

---

## 9. 预留模块占位

实现文件：`app/api/placeholder.py`

以下接口均返回相同结构，用于前端「功能开发中」探测或演示扩展性：

```
GET /api/{module}/placeholder
```

| `{module}` | 说明 |
|------------|------|
| `performance` | 性能测试 |
| `security` | 安全测试 |
| `data-factory` | 测试数据工厂 |
| `reports` | 报告中心 |
| `environments` | 环境配置 |
| `scheduler` | 定时任务 |
| `mobile` | 移动测试 |

**成功响应** `200 OK`

```json
{
  "message": "Coming soon"
}
```

**示例**

```bash
curl -s http://localhost:8000/api/performance/placeholder
```

---

## 10. 页面与静态资源

### 10.1 前端入口

```
GET /
```

返回 `static/index.html`（单页应用）。文件不存在时 `404`：

```json
{
  "detail": "index.html not found"
}
```

### 10.2 静态文件

```
GET /static/{path}
```

- 前端资源、UI 截图等均通过此路径访问。
- 截图由 UI 执行接口写入 `static/screenshots/run_{uuid}.png`。

---

## 11. 数据落库说明

以下接口会写入 SQLite（`test_pilot.db`），详见 [04-数据库设计](./04-数据库设计.md)：

| 接口 | 表 |
|------|-----|
| `POST /api/execute` | `api_test_executions` |
| `POST /api/ui/execute` | `ui_test_executions` |
| `POST /api/bugs` | `bugs` |
| `PUT /api/bugs/{id}` | `bugs`（更新） |
| `DELETE /api/bugs/{id}` | `bugs`（删除） |
| `POST /api/requirements/upload` 等 | `requirements` |
| `POST /api/requirements/{id}/generate-cases` | `test_cases` |
| `PUT /api/test-cases/{id}` | `test_cases`、`case_versions`（快照） |
| `POST /api/test-cases/{id}/execute` | `test_cases` + 执行表 |

**当前未提供**执行历史、Bug 详情的独立 GET 接口；数据已持久化，列表类 API 可在后续版本补充。

---

## 12. 调用示例（curl）

**接口测试：生成 → 执行**

```bash
# 生成
curl -s -X POST http://localhost:8000/api/generate \
  -H "Content-Type: application/json" \
  -d '{"input_text":"测试 GET https://httpbin.org/get 返回 200"}' | jq .

# 执行（将上一步返回的 code 填入）
curl -s -X POST http://localhost:8000/api/execute \
  -H "Content-Type: application/json" \
  -d '{"code":"import requests\n\ndef test_get():\n    assert requests.get(\"https://httpbin.org/get\").status_code == 200\n","input_text":"httpbin get"}' | jq .
```

**Bug：AI 摘要 → 创建**

```bash
curl -s -X POST http://localhost:8000/api/bugs/analyze \
  -H "Content-Type: application/json" \
  -d '{"failure_log":"AssertionError: 404 != 200"}' | jq .

curl -s -X POST http://localhost:8000/api/bugs \
  -H "Content-Type: application/json" \
  -d '{"title":"示例 Bug","description":"由 curl 创建","severity":"low"}' | jq .
```

---

## 13. 错误响应示例

**参数校验** `422`

```json
{
  "detail": [
    {
      "type": "missing",
      "loc": ["body", "input_text"],
      "msg": "Field required",
      "input": {}
    }
  ]
}
```

**Bug 不存在** `404`

```json
{
  "detail": "Bug 42 not found"
}
```

**AI 服务失败** `500`

```json
{
  "detail": "Connection error."
}
```

---

## 14. 前端对接参考

`static/index.html` 中使用的路径（与本文档一致）：

| 功能 | 方法 | 路径 |
|------|------|------|
| 接口生成 | POST | `/api/generate` |
| 接口执行 | POST | `/api/execute` |
| UI 生成 | POST | `/api/ui/generate` |
| UI 执行 | POST | `/api/ui/execute` |
| Bug 列表 | GET | `/api/bugs` |
| 需求上传 | POST | `/api/requirements/upload` |
| 用例列表 | GET | `/api/test-cases` |
| 用例执行 | POST | `/api/test-cases/{id}/execute` |
| 性能占位 | GET | `/api/performance/placeholder` |

---

## 15. 版本变更记录

| 版本 | 日期 | 变更 |
|------|------|------|
| v1.0 | 2026-05-16 | 初稿（含 `/api/v1/projects` 等未实现路由） |
| v1.1 | 2026-05-19 | 与代码实现对齐：移除项目管理/用例库旧 API；补充 Bug、UI、占位路由；标注 `analyze_failure` 为规划项 |
| v1.2 | 2026-05-19 | 新增 §7 需求文档、§8 用例库 API；占位路由移除 `case-library` |

---

**文档状态**：已与 `app/api/*.py` 实现对齐  
**下次更新**：新增 `POST /api/analyze_failure` 或执行历史 GET 接口后同步 §3、§4、§9
