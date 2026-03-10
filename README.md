# 多语言SKU描述生成系统 · Multi-Language SKU Description System

> 将中文商品详情页自动翻译并优化为英/日/德/法等语种的电商Listing。  
> Automatically translate and optimise Chinese product descriptions into
> e-commerce-ready listings in English, Japanese, German, French and more.

---

## 目录 · Contents

1. [架构设计 · Architecture](#架构设计--architecture)
2. [功能特性 · Features](#功能特性--features)
3. [本地快速启动 · Local Quickstart](#本地快速启动--local-quickstart)
4. [Docker Compose 全栈部署](#docker-compose-全栈部署)
5. [API 文档 · API Reference](#api-文档--api-reference)
6. [目录结构 · Project Structure](#目录结构--project-structure)
7. [配置 · Configuration](#配置--configuration)
8. [测试 · Testing](#测试--testing)
9. [生产规模方案 · Production Scale](#生产规模方案--production-scale)

---

## 架构设计 · Architecture

```
┌──────────────────────────────────────────────────────────────┐
│  客户端 / Client                                               │
│  (ERP · 运营平台 · Admin UI)                                    │
└────────────────────┬─────────────────────────────────────────┘
                     │ HTTP POST /api/v1/skus
                     ▼
┌──────────────────────────────────────────────────────────────┐
│  FastAPI  (REST API Layer)                                    │
│  • 接收中文SKU描述                                              │
│  • 幂等写入 SQLite / PostgreSQL                                 │
│  • 派发异步翻译任务                                              │
└──────────┬─────────────────────────────┬─────────────────────┘
           │ BackgroundTasks (本地)        │ Celery apply_async (生产)
           ▼                             ▼
┌──────────────────┐         ┌───────────────────────────────┐
│  FastAPI Worker  │         │  Redis Broker                  │
│  (in-process)    │         │  (消息队列)                      │
└──────────────────┘         └──────────────────┬────────────┘
                                                │
                                                ▼
                              ┌─────────────────────────────┐
                              │  Celery Worker Processes     │
                              │  (可水平扩展)                  │
                              └────────────┬────────────────┘
                                           │
                                           ▼
                              ┌─────────────────────────────┐
                              │  Translation Agent           │
                              │                             │
                              │  MockProvider  (本地测试)     │
                              │  OpenAIProvider (生产)       │
                              │                             │
                              │  LLM Prompt Strategy:        │
                              │  • 翻译 + 本地化               │
                              │  • 标题优化 (60-80字)          │
                              │  • 5条核心卖点                  │
                              │  • 详细产品描述 (150-300词)     │
                              │  • 12个SEO关键词               │
                              └────────────┬────────────────┘
                                           │
                                           ▼
                              ┌─────────────────────────────┐
                              │  SQLite / PostgreSQL         │
                              │  (SKUs + Translations)       │
                              └─────────────────────────────┘
```

### 核心设计原则

| 原则 | 实现方式 |
|------|----------|
| **异步解耦** | 接收请求立即返回202，翻译在后台并发执行 |
| **可水平扩展** | Celery worker可独立扩展，处理百万级SKU |
| **幂等性** | 同一SKU重复提交只创建一条记录 |
| **独立重试** | 每个语言翻译任务独立重试，互不影响 |
| **零依赖启动** | MockProvider + SQLite + BackgroundTasks，无需任何外部服务 |
| **渐进式升级** | 本地→Docker→K8s 无缝切换 |

---

## 功能特性 · Features

- ✅ **多语言支持**: 英语、日语、德语、法语（可扩展任意语言）
- ✅ **异步处理**: FastAPI BackgroundTasks（本地）或 Celery（生产）
- ✅ **LLM优化**: 不仅翻译，还针对目标市场优化标题、卖点、SEO关键词
- ✅ **幂等API**: 同一SKU重复提交安全处理
- ✅ **批量提交**: 单次请求最多100个SKU
- ✅ **状态追踪**: 每个翻译任务独立状态（pending/processing/completed/failed）
- ✅ **失败重试**: `/retranslate` 接口重新处理失败的翻译
- ✅ **本地测试**: MockProvider无需API Key，23个测试用例全覆盖
- ✅ **生产就绪**: Docker Compose一键启动完整栈（Redis + API + Worker + Flower）

---

## 本地快速启动 · Local Quickstart

**要求**: Python 3.11+，无需Docker，无需Redis，无需API Key。

```bash
# 1. 克隆并进入项目
git clone https://github.com/sanchez0623/multi_lang_sku_desc_sys.git
cd multi_lang_sku_desc_sys

# 2. 安装依赖
pip install -r requirements.txt

# 3. 启动服务（使用内置Mock翻译引擎）
LLM_PROVIDER=mock uvicorn app.main:app --reload

# 4. 访问API文档
# http://127.0.0.1:8000/docs   ← Swagger UI
# http://127.0.0.1:8000/redoc  ← ReDoc
```

### 快速测试

```bash
# 提交一个SKU
curl -X POST "http://127.0.0.1:8000/api/v1/skus" \
  -H "Content-Type: application/json" \
  -d '{
    "sku_code": "BT-001",
    "name_zh": "无线蓝牙耳机",
    "description_zh": "高品质无线蓝牙耳机，支持主动降噪，续航30小时。",
    "category": "Electronics"
  }'

# 查看翻译结果（后台任务完成后约1-2秒）
curl "http://127.0.0.1:8000/api/v1/skus/BT-001"

# 批量提交
curl -X POST "http://127.0.0.1:8000/api/v1/skus/batch" \
  -H "Content-Type: application/json" \
  -d '{"items": [
    {"sku_code":"SKU-A","name_zh":"产品A","description_zh":"高品质产品A，材质优异，经久耐用。"},
    {"sku_code":"SKU-B","name_zh":"产品B","description_zh":"创新产品B，采用最新技术工艺。","target_languages":["en","ja"]}
  ]}'

# 查看所有SKU（支持分页和状态过滤）
curl "http://127.0.0.1:8000/api/v1/skus?page=1&page_size=20&status=completed"
```

### 使用真实OpenAI API

```bash
# 复制环境变量模板
cp .env.example .env

# 编辑 .env
LLM_PROVIDER=openai
OPENAI_API_KEY=sk-your-key-here

# 启动
uvicorn app.main:app --reload
```

---

## Docker Compose 全栈部署

包含: **Redis** + **FastAPI API** + **Celery Worker (4并发)** + **Flower监控UI**

```bash
# 1. 复制并配置环境变量
cp .env.example .env
# 可选: 设置 OPENAI_API_KEY 使用真实翻译

# 2. 启动所有服务
docker-compose up --build

# 访问地址:
# API:     http://localhost:8000
# Docs:    http://localhost:8000/docs
# Flower:  http://localhost:5555  (Celery任务监控)
```

生产模式自动启用 `USE_CELERY=true`，任务通过 Redis 分发给 Worker 进程。

---

## API 文档 · API Reference

### `POST /api/v1/skus` — 提交SKU翻译

**请求体**:
```json
{
  "sku_code": "PRODUCT-001",
  "name_zh": "无线蓝牙耳机",
  "description_zh": "高品质无线蓝牙耳机，支持主动降噪...",
  "category": "Electronics",
  "target_languages": ["en", "ja", "de", "fr"]
}
```

**响应** (202 Accepted):
```json
{
  "id": 1,
  "sku_code": "PRODUCT-001",
  "status": "processing",
  "translations": [
    {"language": "en", "status": "pending"},
    {"language": "ja", "status": "pending"},
    {"language": "de", "status": "pending"},
    {"language": "fr", "status": "pending"}
  ]
}
```

### `GET /api/v1/skus/{sku_code}` — 查询翻译结果

**响应** (翻译完成后):
```json
{
  "sku_code": "PRODUCT-001",
  "status": "completed",
  "translations": [
    {
      "language": "en",
      "status": "completed",
      "title": "Premium Wireless Bluetooth Headphones with Active Noise Cancellation",
      "bullet_points": [
        "🎧 Up to 30 hours playtime – all-day listening without interruption",
        "🔇 Active Noise Cancellation – block out distractions anywhere",
        "🎵 Hi-Fi Sound Quality – rich bass and crystal-clear highs",
        "🏃 Ergonomic Design – lightweight for sports and daily commute",
        "📱 Universal Compatibility – pairs with any Bluetooth device"
      ],
      "description": "Experience premium audio with our wireless headphones...",
      "search_keywords": ["wireless bluetooth headphones", "noise cancelling headphones", ...]
    }
  ]
}
```

### 完整API列表

| 方法 | 路径 | 说明 |
|------|------|------|
| `POST` | `/api/v1/skus` | 提交单个SKU（202异步） |
| `POST` | `/api/v1/skus/batch` | 批量提交（最多100个） |
| `GET` | `/api/v1/skus` | 列出所有SKU（分页+状态过滤） |
| `GET` | `/api/v1/skus/{sku_code}` | 获取SKU及所有翻译结果 |
| `POST` | `/api/v1/skus/{sku_code}/retranslate` | 重试失败的翻译 |
| `GET` | `/api/v1/tasks/{task_id}` | 查询Celery任务状态 |
| `GET` | `/health` | 健康检查 |

---

## 目录结构 · Project Structure

```
multi_lang_sku_desc_sys/
├── app/
│   ├── main.py              # FastAPI应用入口 + lifespan
│   ├── config.py            # 配置管理 (pydantic-settings)
│   ├── database.py          # SQLAlchemy引擎 + 会话工厂
│   ├── models.py            # ORM模型 (SKU, Translation)
│   ├── schemas.py           # Pydantic请求/响应模型
│   ├── api/
│   │   └── v1/
│   │       └── skus.py      # REST路由 (CRUD + 任务派发)
│   ├── services/
│   │   └── translation.py   # 翻译Agent (Mock + OpenAI) + 持久化服务
│   └── workers/
│       ├── celery_app.py    # Celery实例配置
│       └── tasks.py         # 异步翻译任务
├── tests/
│   ├── conftest.py          # 测试固件 (in-memory DB + 任务mock)
│   └── test_skus.py         # 23个集成+单元测试
├── docker-compose.yml       # 完整开发栈
├── Dockerfile               # 应用镜像
├── requirements.txt         # Python依赖
└── .env.example             # 配置模板
```

---

## 配置 · Configuration

所有配置通过环境变量或 `.env` 文件设置:

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `LLM_PROVIDER` | `mock` | `mock`(本地测试) 或 `openai`(生产) |
| `OPENAI_API_KEY` | 空 | OpenAI API密钥 |
| `OPENAI_MODEL` | `gpt-4o-mini` | 使用的模型 |
| `TARGET_LANGUAGES` | `en,ja,de,fr` | 目标翻译语言列表（逗号分隔） |
| `USE_CELERY` | `false` | `false`=BackgroundTasks(本地), `true`=Celery(生产) |
| `DATABASE_URL` | `sqlite:///./sku_descriptions.db` | 数据库连接串 |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Redis Broker地址 |
| `LLM_MAX_RETRIES` | `3` | LLM调用失败重试次数 |

---

## 测试 · Testing

测试套件无需任何外部服务（无Redis、无OpenAI）:

```bash
# 运行所有测试
python -m pytest tests/ -v

# 运行特定测试
python -m pytest tests/test_skus.py::test_translation_has_required_fields -v
```

**测试覆盖范围** (23个测试):
- ✅ 健康检查
- ✅ SKU提交 (单个 + 批量)
- ✅ 幂等性验证
- ✅ 翻译内容字段完整性 (title, 5条卖点, description, ≥10关键词)
- ✅ 分页查询
- ✅ 状态过滤
- ✅ 404处理
- ✅ 重新翻译接口
- ✅ 输入验证
- ✅ MockAgent各语言输出
- ✅ 未知语言回退
- ✅ Provider工厂

---

## 生产规模方案 · Production Scale

### 百万SKU/天的架构演进

```
阶段1 (MVP · 本地)     →  阶段2 (小规模)    →  阶段3 (大规模)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
单机 FastAPI              Docker Compose       Kubernetes
SQLite                    PostgreSQL           PostgreSQL (RDS)
BackgroundTasks           Redis + Celery       Redis Cluster + Celery
MockProvider              OpenAI GPT-4o-mini   批量API + 多Provider
单线程                    4 workers            水平扩展 N workers
```

### 生产优化建议

1. **LLM成本控制**
   - 使用`gpt-4o-mini`代替`gpt-4`（约10倍价格差）
   - 相似描述使用Redis缓存（key=hash(description_zh+language)）
   - 使用OpenAI Batch API（50%折扣，24h异步处理）

2. **吞吐量计算**
   - 百万SKU/天 × 4语言 = 400万翻译任务/天 ≈ 46翻译/秒
   - 单个GPT-4o-mini调用约1-3秒，需 46-138 并发worker
   - Celery + Redis 水平扩展可轻松满足

3. **数据库优化**
   - 迁移到PostgreSQL（生产推荐）
   - 在`sku_code`, `status`, `created_at`上建索引
   - 已完成翻译归档到冷存储（如S3）

4. **可观测性**
   - Flower UI 实时监控Celery队列（port 5555）
   - Prometheus + Grafana 监控翻译延迟和成功率
   - Sentry 错误追踪和告警

5. **多Provider容灾**
   - 扩展`TranslationAgent`接口支持 Azure OpenAI / Claude / 本地模型
   - 主备Provider自动切换策略

---

## 许可证 · License

MIT License — 详见 [LICENSE](./LICENSE)
