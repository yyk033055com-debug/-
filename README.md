# AI-Test Pilot

面向测试工程师的 **AI 辅助自动化测试平台**：用自然语言生成 **Pytest 接口测试** 与 **Playwright UI 测试** 脚本，在服务端执行并展示结果，配套轻量级 Bug 管理。核心大模型为 [DeepSeek](https://www.deepseek.com/)。

适合技术面试演示、PoC 与单机部署场景。

---

## 功能概览

| 模块 | 说明 | 状态 |
|------|------|------|
| 接口测试 | 自然语言 → Pytest + Requests → 执行 → 日志 | ✅ |
| UI 测试 | 自然语言 → Playwright → 执行 → 截图 | ✅ |
| Bug 管理 | CRUD、失败日志 AI 摘要（API） | ✅ |
| 智能失败分析 | `POST /api/analyze_failure` | 📋 规划中 |
| 性能 / 安全 / 报告等 | 侧栏预留 + 占位 API | 占位 |

---

## 快速开始

```bash
git clone <your-repo-url> ai-test-pilot
cd ai-test-pilot

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
playwright install chromium

# 配置 DeepSeek API Key
echo 'DEEPSEEK_API_KEY=sk-your-key' > .env
chmod 600 .env

export $(grep -v '^#' .env | xargs)
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

浏览器访问：**http://localhost:8000/**

- API 文档：http://localhost:8000/docs  
- 详细步骤见 [docs/05-开发指南.md](docs/05-开发指南.md)  
- 生产部署见 [docs/06-部署运维.md](docs/06-部署运维.md)

---

## 技术栈

| 层次 | 技术 |
|------|------|
| 后端 | FastAPI、Uvicorn、SQLAlchemy |
| AI | DeepSeek API（OpenAI Python SDK） |
| 执行 | pytest、Playwright |
| 数据库 | SQLite（`test_pilot.db`） |
| 前端 | `static/index.html`（Tailwind CDN + 原生 JS） |

---

## 项目结构

```
ai-test-pilot/
├── app/
│   ├── main.py                 # 应用入口
│   ├── database.py             # ORM 模型
│   ├── api/                    # 路由：api_test, ui_test, bugs, placeholder
│   └── services/               # deepseek_service, executor
├── static/
│   ├── index.html              # 前端 SPA
│   └── screenshots/            # UI 测试截图
├── docs/                       # 项目文档（见 docs/README.md）
├── .ai/system_prompts.txt      # Playwright Prompt 规范
├── requirements.txt
└── test_pilot.db               # 运行时生成（勿提交）
```

---

## 文档索引

完整文档见 **[docs/README.md](docs/README.md)**：

| 文档 | 说明 |
|------|------|
| [01-需求规格说明书](docs/01-需求规格说明书.md) | 功能与非功能需求 |
| [02-架构设计](docs/02-架构设计.md) | 总体架构与模块划分 |
| [03-API接口文档](docs/03-API接口文档.md) | REST API 契约 |
| [04-数据库设计](docs/04-数据库设计.md) | SQLite 表结构 |
| [05-开发指南](docs/05-开发指南.md) | 本地开发与扩展 |
| [06-部署运维](docs/06-部署运维.md) | 部署、巡检、故障排查 |
| [07-面试演示剧本](docs/07-面试演示剧本.md) | 8–12 分钟演示脚本 |

---

## 环境变量

| 变量 | 必填 | 说明 |
|------|------|------|
| `DEEPSEEK_API_KEY` | 是 | DeepSeek API 密钥，仅服务端使用 |

---

## 面试演示

按 [docs/07-面试演示剧本.md](docs/07-面试演示剧本.md) 操作即可，建议演示前执行：

```bash
curl -sf http://localhost:8000/ && curl -s http://localhost:8000/api/performance/placeholder
```

---

## 许可证

未指定许可证时，默认保留所有权利；如需开源请补充 `LICENSE` 文件。
