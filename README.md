<div align="center">

# 🧭 Compassio

**Heart Education Compass for Schools**

*Guide early. Grow strong.* — **提前指引，向阳成长。**

一个由大模型驱动的校级心理健康测评系统：
既是指引方向的**罗盘**，也是带着关怀去守护成长的陪伴。

> 我们不贴标签、不制造焦虑。每一次测评，都只是一次温柔地看见自己。

</div>

---

## 它能做什么

| 角色 | 能做的事 |
|---|---|
| **校级管理员** | 导入师生名单 → 自动生成账号与初始密码（可打印下发）→ 查看班级完成率与预警通知 → 按班级把学生结果分发给班主任 |
| **班主任（教师）** | 收到分发后查看本班学生的筛查结果（可打印）；本人也可做教师自评 |
| **学生** | 登录后选择适合学段的量表作答，全程单题呈现、可断点续答；作答情况由大模型实时调整出题节奏；完成后看到自己的报告与结论 |
| **教师本人** | 填写教师量表 — **结果仅本人可见，任何管理员不可见** |

## 界面预览

<p align="center">
  <img src="docs/screenshots/home.jpg" width="840">
  <br>
  <sub>首页 · Compassio 心育罗盘：系统简介 / 核心优势 / 三套量表 / 适用角色</sub>
</p>

| <img src="docs/screenshots/student.jpg" width="430"> | <img src="docs/screenshots/teacher.jpg" width="430"> |
|:---:|:---:|
| **学生端 · 我的报告**<br>学生信息 · 雷达图 · LLM 发展性反馈 · 打印 | **班主任端 · 本班学生结果**<br>自动可见 · 维度得分 · 关注提示 · 导出 |

<p align="center">
  <img src="docs/screenshots/admin.jpg" width="840">
  <br>
  <sub>管理员端 · 账号管理：导入师生、同名教师按班级区分、顶部危机预警横幅</sub>
</p>

> 截图中的姓名与账号均已做脱敏处理。

## 测评量表

| 量表 | 对象 | 结构 | 计分 |
|---|---|---|---|
| **MHT 心理健康诊断测验** | 小学四年级至高中 | 100 题：8 个内容量表（学习焦虑/对人焦虑/孤独/自责/过敏/身体症状/恐怖/冲动）+ 效度量表（测谎 10 题，≥7 作废） | 是=1 否=0；总分≤55 正常 / 56–64 欠佳 / ≥65 重点 |
| **MSSMHS 中国中学生心理健康量表** | 初中/高中 | 60 题 × 10 维度（强迫/偏执/敌对/人际敏感/抑郁/焦虑/学习压力/适应/情绪波动/心理不平衡） | 1–5 分；因子分≥2 提示问题，≥3 中度及以上 |
| **PHQ-9 抑郁筛查** | 初中/高中/大学 | 9 题 · 过去两周 | 0–3 分；0–4 无/极轻，5–9 轻度，10–14 中度，≥15 建议转介；第 9 题阳性触发危机预警 |
| **GAD-7 焦虑筛查** | 初中/高中/大学 | 7 题 · 过去两周 | 0–3 分；0–4 无/极轻，5–9 轻度，10–14 中度，≥15 建议转介 |
| **DASS-21 抑郁-焦虑-压力** | 高中/大学 | 21 题 × 3 维度（抑郁/焦虑/压力，各 7 题） | 0–3 分，原始分×2 为标准分，按维度分级；无单一总分 |
| **SDQ 长处和困难问卷（学生自评）** | 初中/高中 | 25 题 × 5 维度（情绪/品行/多动/同伴/亲社会），5 道反向题 | 总困难分 0–14 正常、15–17 边缘、≥18 异常；亲社会分越低越需关注 |
| **教师心理健康评价量表（参考版）** | 教师 | 60 题 × 4 维度（自我/社会/工作/生活），6 点计分 | 分数越高心理健康资源越充分 |

> PHQ-9、GAD-7 可免费使用；DASS-21、SDQ 免费用于非商业用途，商业部署前请确认授权。所有量表结果均为发展性筛查参考，不构成医学诊断。

> ⚠️ 教师量表当前为**自编参考版**（结构参照俞国良等 2010 公开文献），非原版量表、信效度未经检验，仅作发展性自我觉察。获得原版题目后，管理员在后台上传新 JSON 即可热替换，系统无需改代码。

## 大模型的角色（安全边界）

- ✅ **实时调整出题**：根据已答情况动态选择下一题（高风险维度优先探查、保证覆盖与效度题必答）
- ✅ **生成测评结论**：筛查语言（非诊断）、正向框架、可执行建议 + 关怀语；失败时自动回退到模板结论
- 🫶 **LLM 介入时有可见反馈**：等待超过 400ms 才出现「正在为你斟酌下一题…」（正常命中预取不闪烁）；检查点生效时提示「已结合你的作答，微调了后面的题目顺序」
- ✅ **极端预警**：命中危机题（如 MHT 85/97、MSSMHS 30、PHQ-9 第 9 题）→ **第一批时间**通知校级管理员（站内中心，可扩展企业微信/webhook）
- 🚫 **绝不参与计分**：计分是纯确定性引擎，严格按量表 JSON 定义
- 💰 **成本可控（融合策略）**：规则负责每一题的选题，LLM 每 12~20 题随机检查点才参与一次（一份 100 题 MHT 约 5~8 次调用，而非 84 次）；可用 `ADAPTIVE_STRATEGY=rules_only` 完全关闭 LLM 参与
- 🚫 **教师预警不通知任何人**：只作为自我关怀提示呈现给教师本人

## LLM 支持

统一 OpenAI 兼容抽象，预置（管理员界面可配、可自测连通性）：

`opencode-go`（默认）/ `deepseek` / `qwen`（阿里百炼）/ `zhipu`（智谱 GLM）/ `openrouter` / `volcano`（火山方舟）/ `kimi`（月之暗面）/ `ollama`（本地）/ `custom`（任意 OpenAI 兼容端点）

> 项目实测默认通路：`https://opencode.ai/inference/go/v1` + `deepseek-v4.1-flash`，网关要求每次请求携带 `x-opencode-session` 头（系统已自动处理）。

## 架构

```
┌──────────────┐   ┌───────────────────┐   ┌────────────────────┐
│ Vue3 + TS +  │──▶│ FastAPI (async)   │──▶│ PostgreSQL (CNPG)  │
│ Element Plus │   │ uvicorn×workers │   │ Redis (会话/限流)  │
│ ECharts 雷达 │   │ JWT + RBAC        │   └────────────────────┘
└──────────────┘   │ LLM 抽象 (httpx)  │──▶ openai-compatible 网关
   nginx 托管       └───────────────────┘
```

代码同仓库双部署形态：

- **传统部署**：`deploy/compose/docker-compose.yml`（Postgres + Redis + backend + frontend nginx，4 条命令起）
- **集群部署**：`deploy/k8s`（kustomize：CNPG PG、Redis、双 Deployment、Traefik Ingress `compassio.xyz`）

<p align="center">
  <img src="docs/screenshots/gitops-argocd.jpg" width="840">
  <br>
  <sub>GitOps 部署拓扑（ArgoCD 应用视图）：Ingress → 前后端 Service/Pod → PostgreSQL / Redis</sub>
</p>

## 测试数据（开箱可用）

`testdata/` 内置本校真实名册（九年级 16 个班）：

| 文件 | 用途 | 表头 |
|---|---|---|
| `testdata/教师导入表.xlsx` | 先导入教师 | `姓名,手机号,性别,班级,是否班主任`（性别可留空→"未知"；16 位班主任已标"是"） |
| `testdata/学生导入表.xlsx` | 后导入学生 | `姓名,班级,性别,班主任`（887 行） |
| `testdata/工作簿2.xlsx` | 原始两表工作簿（students / teacher） | 保留备查 |
| `testdata/账号名单/` | 导入后生成的账号名单（**含初始密码，不入 git**） | xlsx 可打印下发 |

> **顺序很重要**：学生的"班主任"列按姓名在教师里匹配，必须先导教师再导学生。
> **导入非幂等**：同一份表重复导入会产生带序号后缀的重复账号（如 `s23baihexiang2`），重复前请先清理（见 `docs/02-CI-CD运维手册.md` 第七节）。

## 快速开始

### 传统（compose）

```bash
cd deploy/compose
cp .env.example .env      # 编辑密码/LLM key
docker compose up -d
# 访问 http://<主机>/
```

首次启动自动建表并装载题目库。**管理员账号需手动初始化**（未内建 seed）：

```bash
docker compose exec backend python -c "
import asyncio
from app.db import get_sessionmaker
from app.models import User, UserRole
from app.security import hash_password
async def main():
    sm = get_sessionmaker()
    async with sm() as s:
        s.add(User(role=UserRole.SCHOOL_ADMIN, username='admin',
                   password_hash=hash_password('Compassio@2026'),
                   must_change_password=True, real_name='系统管理员', gender='男', is_active=True))
        await s.commit()
asyncio.run(main())"
```

默认管理员：`admin / Compassio@2026`（建议尽快自行修改密码）。

导入顺序（重要）：

1. 先到「导入师生 → 教师」上传教师表（含 `班级,是否班主任`），生成教师账号并登记班主任；
2. 再到「导入师生 → 学生」上传学生表（`姓名,班级,性别,班主任`），学生按班级 + 班主任姓名关联；同名教师按「所在班级」区分，不会错配。

（K8s 环境同理：`kubectl exec -n compassio deploy/compassio-backend -- python -c "..."`）

### 集群（GitOps 全自动）

本仓库代码 push 会自动：GitLab webhook → Tekton Pipeline（BuildKit 构建 backend/frontend 双镜像）→ Harbor（自动漏洞扫描）→ `compassio-gitops` 仓库 bump image tag → ArgoCD 自动同步 → Traefik 暴露 `http://compassio.xyz`（用户在访问侧绑定 hosts 指向 LB `10.0.0.252`）。

手动同步：`argocd app sync compassio`

## 命令速查

| 场景 | 命令 |
|---|---|
| 本地跑后端测试 | `cd backend && python -m pytest -q` |
| 本地前端构建 | `cd frontend && npm install && npm run build` |
| 看 CI 进度 | `kubectl get pipelineruns -n cicd \| grep compassio` |
| 看 Harbor 扫描 | Harbor UI → 项目 compassio → 制品 → 扫描报告 |
| 重置某师生密码 | 管理后台 → 账号管理 → 重置密码 |
| 替换教师量表题库 | 管理后台 → 题目库管理 → teacher_ref → 上传新 JSON |

## 着重声明

- 所有结果属于**发展性筛查参考**，不构成医学诊断；高分提示联系学校心理老师或专业机构
- 学生心理健康数据按班级最小化分发给班主任；教师数据仅本人可见；系统保留审计日志
- Pipeline 中 LLM 超时/失败均自动回退，不影响可用性

## 技术文档

- [`SPEC.md`](SPEC.md) — 完整技术规格（施工图：数据模型/权限矩阵/自适应算法/LLM 抽象/部署）
- [`docs/01-全过程实录.md`](docs/01-全过程实录.md) — 本次交付全过程、配置细节与注意事项
- [`docs/02-CI-CD运维手册.md`](docs/02-CI-CD运维手册.md) — Tekton/Harbor/GitOps/ArgoCD/隧道运维手册
- [`docs/30-PostgreSQL运维手册.md`](docs/30-PostgreSQL运维手册.md) — PG/MySQL 差异、CNPG 运维、权限与故障排查

## 仓库说明（双托管）

- **GitLab**（`192.168.67.201/digitalsupply/compassio`）：内部主仓库，Tekton CI/CD + Harbor + ArgoCD GitOps 全自动部署；
- **GitHub**（`github.com/digitalsupply/compassio`）：公开镜像仓库（截图/README 为对外展示），内容以 GitLab 为准同步。

推送 GitLab main 即完成发布；GitHub 镜像定期同步。
