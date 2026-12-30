<div align="center">

<img src="assets/logo.svg" width="88" alt="AiQuizForge logo" />

# AiQuizForge

**把 Markdown 笔记变成自适应测验，并真正记住它们。**

结构感知分块 · 题目质量门控 · BKT 掌握度 · SM-2 间隔复习 · 可私有化部署

[![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![Django](https://img.shields.io/badge/Django-5.2-092E20?logo=django&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![Vue](https://img.shields.io/badge/Vue-3-4FC08D?logo=vue.js&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.136-009688?logo=fastapi&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![MySQL](https://img.shields.io/badge/MySQL-8.0-4479A1?logo=mysql&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![Redis](https://img.shields.io/badge/Redis-7-DC382D?logo=redis&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

[English](README.md) | **简体中文**

</div>

---

## 为什么是 AiQuizForge？

大多数 AI 出题工具停在“生成题目”。AiQuizForge 把学习闭环补全：

1. **写**：用 Markdown 记录笔记。
2. **出题**：结构感知分块 + 题目质量门控，生成单选、多选与判断题。
3. **答题**：答完后用 BKT 更新每个知识点的掌握度。
4. **练习**：按最近发展区（ZPD）自适应选题。
5. **复习**：用 SM-2 在遗忘前安排复习。

## 项目截图

| 笔记工作台 | AI 生成测验 |
|:---:|:---:|
| ![笔记工作台](assets/screenshots/notes.png) | ![测验](assets/screenshots/quiz.png) |

| 学习分析 | 答题历史 |
|:---:|:---:|
| ![学习分析](assets/screenshots/analytics.png) | ![答题历史](assets/screenshots/history.png) |

| Markdown 编辑器 | 个人主页 |
|:---:|:---:|
| ![Markdown 编辑器](assets/screenshots/editor.png) | ![个人主页](assets/screenshots/profile.png) |

| 出题进度 | 掌握度排行 |
|:---:|:---:|
| ![出题进度](assets/screenshots/generating.png) | ![掌握度排行](assets/screenshots/mastery-rank.png) |

| 到期复习 | 回收站 |
|:---:|:---:|
| ![到期复习](assets/screenshots/review-due.png) | ![回收站](assets/screenshots/trash.png) |

## 功能

### 学习闭环
- **Markdown 笔记**：单栏编辑器，支持编辑/预览切换与字数统计。
- **长笔记出题**：基于标题与句子边界的结构感知分块，AI 服务内按块并发调用模型，一次生成 1–10 道单选、多选与判断题（可选题型，按轮询分配）。
- **题目质量门控与判分**：按题型校验选项数与答案集合，配合结构校验、重复选项、万能选项、相似选项、题干等于选项、相似度去重；多选采用严格全对判分，与 BKT 二元观测保持一致，另给出错因分类、分项统计与漏选参考部分得分（不计入主分）；结果页展示「你的答案→正确答案」对照、答题耗时与本次知识点掌握度变化，答题记录支持分页。
- **知识点与 BKT**：自动抽取知识点、题目打标签、按知识点维护掌握度；猜测概率按题型区分（单选 0.25 / 多选 0.10 / 判断 0.50）。
- **自适应练习**：ZPD 选题 + 覆盖奖励，仅从原始题组卷，支持跨笔记、跨笔记本组卷。
- **SM-2 复习**：到期队列、复习卷、复习排程；按答题前掌握度均值（多知识点不取 max）动态修正间隔。
- **学习分析**：知识点雷达图、掌握度排行、正确率曲线（默认仅正式测验，可切换含练习卷）、薄弱点表、针对练习。
- **数据保护**：笔记与笔记本软删除、回收站整批恢复与彻底删除；全量学习数据 JSON 导出。
- **互操作**：导入 Markdown/TXT，导出题目 CSV。

### 工程能力
- **可靠的异步生成**：Celery + Redis、幂等键、指数退避 + 抖动、失败任务 DLQ（`failed_task`）、僵死任务看门狗、SSE 实时进度。
- **共享状态**：Redis 缓存与限流，共享状态不依赖单机内存。
- **可观测性**：`/health/`、Prometheus `/metrics/`，可选 Prometheus + Grafana。
- **测试**：197 个 Django 测试、AI 侧分块/质量/题型测试、查询数回归测试；机制级故障注入 3 项通过。
- **练习卷维护**：临时练习卷打 `is_practice` 标记，惰性清理 + `cleanup_practice_quizzes` 命令回收 30 天前且无作答记录的卷。
- **认证安全**：登录失败锁定、接口限流、refresh 令牌 httpOnly Cookie 轮换与黑名单、登出/改密/找回密码即时吊销旧令牌、注册与找回密码邮箱验证码、SSE 一次性票据。

## 系统架构

```mermaid
flowchart LR
  UI["Vue 3 + Element Plus"] --> API["Django REST API"]
  API --> DB[("MySQL 8")]
  API --> REDIS[("Redis")]
  API --> WORKER["Celery Worker / Beat"]
  WORKER --> AI["FastAPI AI Service"]
  AI --> LLM["DeepSeek / OpenAI 兼容模型"]
```

| 层级 | 技术 |
|---|---|
| 前端 | Vue 3.5、Vite、Element Plus、Pinia、ECharts |
| 后端 | Django 5.2、DRF、SimpleJWT、Celery、Redis |
| 数据库 | MySQL 8.0 |
| AI 服务 | FastAPI 0.136、Pydantic 2.13、OpenAI SDK、结构感知分块 + 质量门控 |
| 基础设施 | Docker Compose、Nginx、Prometheus、Grafana |

## 快速开始

**环境要求**：Docker Desktop + Docker Compose v2。

```bash
git clone https://github.com/boluo140716/AiQuizForge-System.git
cd AiQuizForge-System

# 1. 配置项目密钥（根目录 .env，已被 .gitignore 忽略）
cp .env.example .env
# 编辑 .env：至少填写 SECRET_KEY、DB_PASSWORD、REDIS_PASSWORD、AI_SERVICE_TOKEN
# 已有旧数据卷时，DB_PASSWORD / REDIS_PASSWORD 保持为 root / 123456，否则连不上旧库

# 2. 配置 AI 服务
cp ai_service/.env.example ai_service/.env
# 编辑 ai_service/.env，填写 LLM_API_KEY、LLM_BASE_URL、LLM_MODEL
# INTERNAL_TOKEN 必须与根目录 .env 的 AI_SERVICE_TOKEN 一致

# 3. 启动全部服务
docker compose up -d --build
```

打开 **http://localhost:3000**。

### 演示账号

```bash
docker compose exec backend python scripts/seed_demo.py
```

然后使用 **`demo` / `demo12345`** 登录。

### 环境变量

| 变量 | 位置 | 说明 |
|---|---|---|
| `SECRET_KEY` | 根目录 `.env` | Django 签名密钥，必须为随机长字符串 |
| `DB_PASSWORD` / `REDIS_PASSWORD` | 根目录 `.env` | 数据库与 Redis 密码，同时用于初始化容器 |
| `AI_SERVICE_TOKEN` | 根目录 `.env` | 后端调用 AI 服务的内部令牌 |
| `DEBUG` / `ALLOWED_HOSTS` | 根目录 `.env` | 默认 `false` / `localhost,127.0.0.1,backend`；用域名或局域网 IP 访问时追加到 `ALLOWED_HOSTS` |
| `AUTH_COOKIE_SECURE` | 根目录 `.env` | 部署到 HTTPS 后设为 `true` |
| `EMAIL_*` / `DEFAULT_FROM_EMAIL` | 根目录 `.env` | 默认使用控制台邮件后端，验证码输出在 `docker compose logs -f backend`；真实发信改为 `django.core.mail.backends.smtp.EmailBackend` 并填写 SMTP |
| `LLM_API_KEY` | `ai_service/.env` | OpenAI 兼容服务的 API Key |
| `LLM_BASE_URL` | `ai_service/.env` | 例如 `https://api.deepseek.com/v1` |
| `LLM_MODEL` | `ai_service/.env` | 例如 `deepseek-chat` |
| `USE_MOCK` | `ai_service/.env` | 开发时可设为 `true`，跳过真实 LLM 调用 |
| `INTERNAL_TOKEN` | `ai_service/.env` | 必须与根目录 `.env` 的 `AI_SERVICE_TOKEN` 一致 |

> **安全提示**：敏感配置全部来自根目录 `.env`（不提交 Git），`docker-compose.yml` 不再内置密码或密钥。公网部署前请修改所有 `.env.example` 中的占位值，启用 HTTPS 并设置 `AUTH_COOKIE_SECURE=true`。

> **账号安全**：注册需邮箱验证码（默认从 `docker compose logs -f backend` 查看）；登录连续失败 5 次锁定 15 分钟；refresh 令牌只存放在 httpOnly Cookie 并每次刷新轮换；登出/改密/找回密码会使旧令牌立即失效。

## 测试

```bash
# 后端（Linux/macOS）
docker compose run --rm --no-deps --entrypoint python \
  -v "$(pwd)/backend:/app" backend manage.py test

# 后端（Windows PowerShell）
docker compose run --rm --no-deps --entrypoint python `
  -v "D:/path/to/AiQuizForge-System/backend:/app" backend manage.py test

# AI 侧分块 + 质量测试
docker compose exec ai-service python tests/test_quality.py
```

## 可观测性

```bash
docker compose --profile monitoring up -d prometheus grafana
```

| 端点 | 地址 |
|---|---|
| 健康检查 | http://localhost:8000/health/ |
| Prometheus 指标 | http://localhost:8000/metrics/ |
| Prometheus UI | http://localhost:9090 |
| Grafana | http://localhost:3001（`admin` / `admin`） |

Grafana 数据源和 **QuizForge Overview** 看板由 `monitoring/` 自动配置。

## 项目结构

```
AiQuizForge-System/
├── backend/            # Django REST API、BKT、自适应选题、SM-2、Celery
├── frontend/           # Vue 3 SPA、Element Plus、ECharts
├── ai_service/         # FastAPI + LLM 提示词/分块/质量管线
├── monitoring/         # Prometheus + Grafana 配置
├── assets/             # README logo 与项目截图
├── docker-compose.yml
└── README.md
```

## 许可证

MIT — 见 [LICENSE](LICENSE)。
