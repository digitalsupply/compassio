# Redis 在本项目中的使用详解（功能、问题、命令、代码案例）

> 本文以 Compassio 项目实际代码与线上部署为基础，详解 Redis 在本项目中承担的**三项功能**、**解决的问题**、**具体代码案例**、**运维命令**与**用法步骤**，并保留缓存穿透/击穿/雪崩的防护分析。所有命令与代码均可对照仓库与集群复现。

## 一、Redis 基础概念与作用

### 1.1 Redis 是什么

Redis（Remote Dictionary Server）是**基于内存的键值数据库**，以微秒级读写、丰富的数据结构与原子操作著称，是现代后端最常用的中间件之一。

核心特性：

| 特性 | 说明 | 在 Compassio 的体现 |
| --- | --- | --- |
| 内存存储 | 数据在内存，读写微秒级，远高于磁盘 KV | 预取缓存 <20ms 返回 |
| 键值模型 | 以 key-value 为基础，key 是字符串，value 支持多种结构 | 三处场景均为字符串键值 |
| 丰富数据结构 | string / hash / list / set / zset / stream 等 | 本项目主要用 string |
| 原子操作 | `INCR`、`SET NX EX`、pipeline 等单命令原子 | 限流计数、互斥锁 |
| 原生 TTL | `EX` 自动过期，无需手动清理 | 缓存 300s、限流窗口 300s |
| 可持久化 | RDB 快照、AOF 日志（可选） | 本项目 `appendonly no`，不持久化 |
| 淘汰策略 | 内存满时按策略淘汰，避免 OOM | `allkeys-lru` |

**常见数据结构与适用场景**：

| 数据结构 | 典型场景 | Compassio 是否使用 |
| --- | --- | --- |
| string | 缓存、计数、锁、配置 | ✅ 三处场景均用 string |
| hash | 对象属性存储 | ❌ |
| list | 队列、最新 N 条 | ❌ |
| set | 去重、集合运算 | ❌ |
| zset | 排行榜、延迟队列 | ❌ |
| stream | 消息队列 | ❌ |

本项目三处场景（缓存、计数、锁）用 string 即可满足，无需更复杂结构。

### 1.2 Redis 与 PostgreSQL 的定位差异

Redis 与 PG 是**互补而非替代**关系（详细对比见后文"职责边界"一节）：

| | Redis | PostgreSQL |
| --- | --- | --- |
| 存储介质 | 内存（可配持久化） | 磁盘 |
| 读写延迟 | 微秒级 | 毫秒级 |
| 数据模型 | 键值 + 数据结构 | 关系模型 + SQL |
| 一致性 | 最终一致，可丢 | 强一致，持久化 |
| 原生 TTL | 有（`EX`） | 无，需手动清理 |
| 原子计数 | `INCR` 轻量原子 | 需事务 / `SELECT FOR UPDATE` |
| 适用 | 临时、可丢、要共享的状态 | 必须持久化的核心数据 |

**一句话**：PG 管"不能丢的"，Redis 管"临时可丢、要跨 worker 共享的"。

### 1.3 Redis 在后端的通用作用

Redis 在后端架构中的通用价值，Compassio 用到其中四类：

1. **缓存（Cache）**：把慢查询/重计算的结果存内存，后续直接读，降低延迟。→ Compassio 下一题预取缓存。
2. **计数与限流（Counter / Rate Limit）**：原子计数实现滑动窗口限流、调用次数统计。→ Compassio 登录防爆破。
3. **分布式锁/互斥（Lock）**：`SET NX EX` 实现跨进程互斥，保证同一时刻只有一个执行者。→ Compassio LLM 探活单飞。
4. **共享状态（Shared State）**：多进程/多副本共享一份状态，避免"各说各话"。→ 三处场景的底层共同价值。

未使用但常见的还有：会话存储、排行榜（zset）、消息队列（stream/list）、发布订阅（pub/sub）。

### 1.4 Redis 在 Compassio 中的作用概览

Compassio 的 Redis 承担**缓存、计数、互斥**三件事，核心价值是**多 worker 共享 + 失败降级**：

| 作用 | 场景 | 解决的问题 |
| --- | --- | --- |
| 缓存 | 下一题预取 | 消除 `/next` 同步 LLM 往返，延迟秒级 → <20ms |
| 计数 | 登录限流 | 防爆破/撞库，跨 worker 共享失败计数 |
| 互斥 | LLM 探活 | 多 worker 只探活一次，省 LLM 额度 |

设计原则：Redis 是**可选增强**，不可用时全部优雅降级，绝不阻断业务（详见后文"故障与降级"）。

## 二、Redis 在本项目的定位

Redis 在本项目中是**可选的共享状态与缓存中间件**，承担三类功能，贯穿"性能优化、安全防护、依赖探活"三条线：

| 场景 | 代码文件 | Redis 的角色 | 核心键 | 解决的问题 |
| --- | --- | --- | --- | --- |
| 下一题预取缓存 | `app/next_cache.py` | 跨进程共享缓存 | `compassio:next:{assessment_id}` | 消除 `/next` 的同步 LLM 往返，把延迟从秒级压到 <20ms |
| 登录防爆破限流 | `app/ratelimit.py` | 跨进程计数器 | `compassio:login:fail:{哈希用户名}` | 防止撞库/爆破，失败达阈值锁定账号 |
| LLM 探活节流 | `app/main.py` | 跨进程健康记录 + 互斥锁 | `compassio:deps:llm*` | 多 worker 共享探活结果，避免重复打 LLM 网关、浪费额度 |

**设计原则**：Redis 是**可选增强**，不可用时全部优雅降级，绝不阻断业务。这一点贯穿三处实现——每处 Redis 调用失败都有进程内兜底或放行策略。

**连接配置**（`app/config.py:26`）：

```python
redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
```

**连接获取**（`app/db.py:79-86`，懒加载单例，失败返回 None 不抛错）：

```python
def get_redis() -> redis.Redis | None:
    global _redis_client
    if _redis_client is None:
        try:
            _redis_client = redis.from_url(get_settings().redis_url, decode_responses=True)
        except Exception:
            return None
    return _redis_client
```

> `decode_responses=True` 让返回值直接是字符串，无需手动解码。

## 三、Redis 引入解决的三类问题

### 3.1 性能问题：`/next` 的同步 LLM 延迟

**原问题**：每次 `GET /next` 都要同步调用 LLM 选下一题，单次 2–5 秒，用户等待久、LLM 额度消耗大。

**Redis 解法**：在用户答完一题（`/answer`）或开始评估（`/start`）后，**异步预取**下一题并缓存。后续 `/next` 直接读缓存返回，<20ms 出结果。缓存由 Redis 承载，**多 worker 进程共享**（uvicorn 多 worker 场景下，进程内缓存会"各说各话"，必须用 Redis 共享）。

### 3.2 安全问题：登录爆破/撞库

**原问题**：登录接口可被无限次尝试，攻击者可暴力破解密码。

**Redis 解法**：按用户名统计失败次数，达到阈值后锁定一段时间（返回 429）。用 Redis 承载计数器，**多副本/多 worker 共享计数**，且用户名哈希后存储（不落明文账号标识）。

### 3.3 成本与稳定性问题：LLM 探活重复调用

**原问题**：`/api/health` 与 30s 后台任务要探活 LLM 依赖。多 worker 并发探活会重复打 LLM 网关，推理模型单次 2–5s 拖累探针，还浪费付费额度。

**Redis 解法**：探活结果与"本轮谁去探活"都放 Redis，**全集群共享**——每个间隔只有一个 worker 真正探活，其余直接复用结果。用 `SET NX EX` 实现跨进程互斥锁（单飞）。

## 四、部署与配置

**容器部署**（`deploy/compose/docker-compose.yml`）：

```yaml
redis:
  image: redis:7-alpine
  command: ["redis-server", "--maxmemory", "512mb", "--maxmemory-policy", "allkeys-lru"]
  restart: unless-stopped
backend:
  environment:
    REDIS_URL: redis://redis:6379/0
```

**K8s 部署**（`deploy/k8s/base/01-namespace-postgres-redis.yaml`）：

```yaml
- name: redis
  image: redis:7-alpine
  args:
    - redis-server
    - --maxmemory
    - 384mb            # 低于容器内存上限(512Mi)，先淘汰再 OOM
    - --maxmemory-policy
    - allkeys-lru
    - --appendonly
    - "no"
```

**要点**：
- **单实例**，无 Sentinel/Cluster；
- `allkeys-lru`：内存满时按 LRU 淘汰，避免 OOM-kill；
- `appendonly no`：不持久化，作为缓存/计数场景，重启丢缓存可接受（业务有降级兜底）。

## 五、场景一：下一题预取缓存

### 5.1 功能与流程

```
用户答完题(/answer) 或 开始(/start)
        │
        ▼
schedule_prefetch() 异步计算下一题
        │
        ▼
write_next() → 写 Redis(TTL 300s)
        │
        ▼
用户点 下一题(/next)
        │
        ▼
read_next() → 读 Redis(读后即删，一次性消费) → <20ms 返回
```

**核心设计**：缓存是**预取 + 一次性消费**——读完即 `delete`，避免同一题被重复消费；TTL 300s 兜底过期。

### 5.2 代码案例（`app/next_cache.py`）

**写入**（`write_next`，Redis 失败回退进程内缓存）：

```python
async def write_next(assessment_id: int, payload: dict) -> str:
    key = cache_key(assessment_id)                      # compassio:next:{id}
    body = json.dumps(payload, ensure_ascii=False)
    client = get_redis()
    if client is not None:
        try:
            await client.set(key, body, ex=TTL_SECONDS)  # TTL 300s
            inc_next_cache("prefetch_written")
            return "redis"
        except Exception:
            logger.warning("next-cache redis write failed; using local fallback")
    _local_set(key, payload)   # 降级：进程内有界 LRU(500)
    return "local"
```

**读取**（`read_next`，读后删除，一次性消费）：

```python
async def read_next(assessment_id: int) -> dict | None:
    key = cache_key(assessment_id)
    client = get_redis()
    if client is not None:
        try:
            raw = await client.get(key)
            if raw:
                await client.delete(key)   # 读后即删
                inc_next_cache("hit")
                return json.loads(raw)
        except Exception:
            logger.warning("next-cache redis read failed; using local fallback")
    payload = _local_pop(key)               # 降级：进程内 LRU
    ...
    return None
```

**调用处**（`app/routers/assess.py` 的 `/next`）：

```python
cached = await read_next(id)               # 先读缓存
if cached is not None:
    ...                                     # 命中直接用
if not used_cache:
    chosen, transition, ... = await pick_next_item(...)   # 未命中才回源 LLM
```

### 5.3 运维命令

```bash
# 进入 Redis（k8s）
kubectl -n compassio exec -it deploy/compassio-redis -- redis-cli

# 查看某评估的预取缓存
redis-cli GET "compassio:next:42"

# 查看所有 next 键（排查预取是否写入）
redis-cli --scan --pattern "compassio:next:*"

# 查看缓存统计（命中/未命中，来自应用指标 compassio_next_cache_total）
# Grafana 面板：下一题预取缓存（命中/未命中/写入）
```

### 5.4 用法步骤

1. **确认预取开启**：环境变量 `PREFETCH_ENABLED=true`（默认开）；
2. **观察指标**：Grafana 看 `compassio_next_cache_total` 的 `hit`/`miss`/`prefetch_written`；
3. **排查未命中**：`redis-cli --scan --pattern "compassio:next:*"` 看是否有键；无键说明预取未写入（检查 `prefetch_error` 指标与后端日志）；
4. **验证命中**：`GET compassio:next:{id}` 有值，说明预取正常，`/next` 走缓存。

### 5.5 验证预取缓存的作用

核心验证：**缓存命中时 `/next` 延迟远低于未命中**——命中走内存 <20ms，未命中要同步等 LLM 2–5s。

```bash
# 1. 确认预取写入：答完题或开始评估后，检查 Redis 是否有预取键
kubectl -n compassio exec deploy/compassio-redis -- redis-cli --scan --pattern "compassio:next:*"

# 2. 确认键内容与 TTL（应为 300s）
kubectl -n compassio exec deploy/compassio-redis -- redis-cli GET "compassio:next:<assessment_id>"
kubectl -n compassio exec deploy/compassio-redis -- redis-cli TTL "compassio:next:<assessment_id>"

# 3. 验证读后即删：GET 命中后键应消失（一次性消费）
kubectl -n compassio exec deploy/compassio-redis -- redis-cli GET "compassio:next:<assessment_id>"   # 返回 JSON 值
kubectl -n compassio exec deploy/compassio-redis -- redis-cli EXISTS "compassio:next:<assessment_id>"  # 应为 0

# 4. 对比延迟：看缓存命中与 /next 延迟指标
kubectl -n compassio port-forward svc/compassio-backend 8080:8080 &
curl -s localhost:8080/metrics | grep -E 'compassio_next_cache_total|compassio_http_request_duration_seconds'
```

步骤：
1. 选一个进行中的 `assessment_id`，完成一题触发预取，等待几秒让异步预取完成；
2. `--scan` 确认 `compassio:next:{id}` 已写入，`GET` 看 JSON 内容，`TTL` 确认 300s；
3. 调 `/next` 命中缓存，确认读后即删（`EXISTS` 变 0）；
4. 看指标 `compassio_next_cache_total{result="hit"}` 增长，`compassio_http_request_duration_seconds{route="/api/assess/{id}/next"}` 的 P95 应远低于未命中时；
5. **对比实验**：`DEL compassio:next:{id}` 清掉预取键，再调 `/next`，此时未命中走 LLM，延迟应明显升高，`miss` 计数增长——反向证明缓存的作用。

## 六、场景二：登录防爆破限流

### 6.1 功能与流程

```
登录请求 → is_login_locked(username)?
            │ 是 → 直接 429，不查库（避免用"是否200"判定密码对错）
            │ 否 → 查库校验密码
            │     失败 → record_login_failure() 计数+1，返回 401
            │     成功 → clear_login_failures() 清零，返回 token
```

**核心设计**：用户名 SHA-256 哈希后作为键，不存明文账号；`INCR + EXPIRE` 走同一 pipeline，避免"INCR 成功、EXPIRE 失败留下无 TTL 的键"导致永久锁定。

### 6.2 代码案例（`app/ratelimit.py` + `app/routers/auth.py`）

**键生成**（哈希用户名）：

```python
def _key(username: str) -> str:
    digest = hashlib.sha256((username or "").strip().lower().encode("utf-8")).hexdigest()
    return f"{KEY_PREFIX}{digest}"          # compassio:login:fail:{sha256}
```

**计数**（`record_login_failure`，pipeline 保证原子性）：

```python
async def record_login_failure(username: str) -> None:
    client = get_redis()
    if client is None:
        return
    key = _key(username)
    pipe = client.pipeline()
    pipe.incr(key)                       # 计数 +1
    pipe.expire(key, max(1, get_settings().login_rate_limit_window_seconds))  # 刷新 TTL
    await pipe.execute()                 # 同一事务，避免无 TTL 残留
```

**判定锁定**（`is_login_locked`，Redis 不可用 → 永远放行）：

```python
async def is_login_locked(username: str) -> bool:
    client = get_redis()
    if client is None:
        return False                     # Redis 挂了也不阻断登录
    ...
    return int(raw) >= max(1, get_settings().login_rate_limit_attempts)
```

**调用处**（`app/routers/auth.py`）：

```python
if await is_login_locked(payload.username):
    raise HTTPException(status_code=429, detail="登录失败次数过多，请稍后再试",
                        headers={"Retry-After": str(...)})
result = await db.execute(select(User).where(User.username == payload.username))
if user is None or not verify_password(...):
    await record_login_failure(payload.username)   # 失败计数
    raise HTTPException(status_code=401, ...)
await clear_login_failures(payload.username)        # 成功清零
```

### 6.3 运维命令

```bash
# 查看某用户失败计数（用户名需先 SHA-256 哈希）
echo -n "stu_noredis" | sha256sum
redis-cli GET "compassio:login:fail:<sha256值>"

# 手动清零某用户计数（用户找回密码后）
redis-cli DEL "compassio:login:fail:<sha256值>"

# 查看所有被锁定的计数键
redis-cli --scan --pattern "compassio:login:fail:*"

# 统计当前锁定用户数
redis-cli --scan --pattern "compassio:login:fail:*" | wc -l

# 查看键的 TTL（确认是否有残留无 TTL 键）
redis-cli TTL "compassio:login:fail:<sha256值>"
```

### 6.4 用法步骤

1. **确认参数**：`LOGIN_RATE_LIMIT_ATTEMPTS`（默认 10）、`LOGIN_RATE_LIMIT_WINDOW_SECONDS`（默认 300）；
2. **模拟爆破**：对某用户名连续用错密码登录 10 次，第 11 次应返回 429；
3. **排查计数**：`GET compassio:login:fail:<哈希>` 看当前计数与 TTL；
4. **解锁**：用户正确登录自动清零；或运维 `DEL` 手动清零。

### 6.5 验证登录限流的作用

核心验证：**失败达阈值后账号被锁（429），且计数跨 worker 共享、攻击者轮流打两个 worker 也无法绕过**。

```bash
# 1. 准备用户名并哈希（与代码 _key 一致：strip+lower+sha256）
U="stu_noredis"
HASH=$(echo -n "$U" | sha256sum | awk '{print $1}')

# 2. 模拟爆破：连续错密码登录，默认阈值 10，第 11 次起应 429
for i in $(seq 1 12); do
  curl -s -o /dev/null -w "attempt $i -> HTTP %{http_code}\n" \
    -X POST localhost:8080/api/auth/login \
    -H 'Content-Type: application/json' \
    -d "{\"username\":\"$U\",\"password\":\"wrong\"}"
done

# 3. 查 Redis 计数与 TTL（计数应达阈值，TTL ≈ 300）
kubectl -n compassio exec deploy/compassio-redis -- redis-cli GET "compassio:login:fail:$HASH"
kubectl -n compassio exec deploy/compassio-redis -- redis-cli TTL "compassio:login:fail:$HASH"

# 4. 确认多 worker：两个 worker 应看到同一份计数
kubectl -n compassio get pods -l app=compassio-backend -o name
```

步骤：
1. 确认后端为多 worker（`kubectl get pods -l app=compassio-backend` 或 Deployment 副本数 ≥2）；
2. 对某用户名连续错误登录至阈值（默认 10），观察第 11 次起返回 429（`Retry-After` 头提示等待）；
3. `GET compassio:login:fail:<哈希>` 确认计数达阈值，`TTL` 确认窗口 300s；
4. **跨 worker 验证**：两个 worker 查同一计数值一致，证明计数共享——若计数放进程内，攻击者轮流打两个 worker 可各自计数不超限从而绕过，Redis 共享计数绕不过；
5. **解锁验证**：用正确密码登录，`clear_login_failures` 自动清零，`DEL` 键后 `GET` 返回 nil；再试错密码从 1 重新计数。

## 七、场景三：LLM 探活节流

### 7.1 功能与流程

```
/api/health 或 30s 后台任务 → _maybe_llm_check()
    │
    ├─ _shared_llm_health() 读 Redis 健康值
    │     有新鲜值 → 直接复用，不探活
    │
    └─ 无值 → _acquire_slot() 用 SET NX EX 抢探活名额
              抢到 → 探活 → 结果写回 Redis
              没抢到 → 等别的 worker 探活，直接复用
```

**核心设计**：探活结果（`compassio:deps:llm`）+ 探活名额（`compassio:deps:llm:probe`）都放 Redis，多 worker 共享，每个间隔只探活一次。`SET NX EX` 是跨进程互斥锁（防击穿）。

### 7.2 代码案例（`app/main.py`）

**互斥锁（`_acquire_slot`，SET NX EX）**：

```python
async def _acquire_slot(key: str, ttl: int) -> bool:
    """抢占一个跨进程名额（SET NX EX）；Redis 不可用时放行。"""
    client = get_redis()
    if client is None:
        return True
    try:
        return bool(await client.set(key, "1", nx=True, ex=max(1, ttl)))
    except Exception:
        return True
```

**读/写共享健康值**：

```python
async def _shared_llm_health() -> bool | None:
    client = get_redis()
    if client is None:
        return None
    raw = await client.get(LLM_HEALTH_KEY)      # compassio:deps:llm
    return None if raw is None else raw == "1"

async def _store_shared_llm_health(ok: bool, ttl: int) -> None:
    client = get_redis()
    if client is None or ttl <= 0:
        return
    await client.set(LLM_HEALTH_KEY, "1" if ok else "0", ex=ttl)
```

**节流调用**（`_maybe_llm_check`，抢不到名额直接复用）：

```python
shared = await _shared_llm_health()
if shared is not None:
    return shared                       # 有新鲜值，所有 worker 同答案
if not await _acquire_slot(LLM_PROBE_LOCK_KEY, LLM_PROBE_SLOT_SECONDS):
    return None                         # 别的 worker 在探活，本机不重复
ok = await _probe_llm_reachable(provider)
await _store_shared_llm_health(ok, _LAST_LLM_CHECK_TTL)
```

### 7.3 运维命令

```bash
# 查看当前 LLM 健康值
redis-cli GET "compassio:deps:llm"

# 查看探活名额锁（非空说明正有 worker 在探活）
redis-cli GET "compassio:deps:llm:probe"
redis-cli TTL "compassio:deps:llm:probe"

# 手动清除探活锁（探活卡住时强制重置）
redis-cli DEL "compassio:deps:llm:probe"
redis-cli DEL "compassio:deps:llm:ping"

# 查看所有依赖相关键
redis-cli --scan --pattern "compassio:deps:*"
```

### 7.4 用法步骤

1. **观察健康**：`/api/health` 或 Grafana `compassio_dependency_up{dependency="llm"}` 看 LLM 状态；
2. **排查重复探活**：同时看 `compassio:deps:llm:probe` 锁与后端日志，确认是否每个间隔只探活一次；
3. **探活卡住**：若锁长期不释放（TTL 异常），`DEL` 锁强制重置，让下个间隔重新探活；
4. **调间隔**：改 `LLM_REACHABILITY_INTERVAL_SECONDS` / `LLM_PING_INTERVAL_SECONDS`（0=关闭）。

### 7.5 验证探活节流的作用

核心验证：**多个 worker 并发探活时，每个间隔只实际探活一次，LLM 探活次数不随 worker 数增长**。

```bash
# 1. 查看当前探活锁与健康值
kubectl -n compassio exec deploy/compassio-redis -- redis-cli GET "compassio:deps:llm"
kubectl -n compassio exec deploy/compassio-redis -- redis-cli GET "compassio:deps:llm:probe"
kubectl -n compassio exec deploy/compassio-redis -- redis-cli TTL "compassio:deps:llm:probe"

# 2. 清空旧状态，观察一个探活周期
kubectl -n compassio exec deploy/compassio-redis -- redis-cli DEL "compassio:deps:llm" "compassio:deps:llm:probe"

# 3. 看 LLM 探活计数：每个间隔应只 +1（多 worker 共享，而非 +worker数）
kubectl -n compassio port-forward svc/compassio-backend 8080:8080 &
curl -s localhost:8080/metrics | grep -E 'compassio_llm_reachability_total|compassio_dependency_up'

# 4. 观察锁流转：探活进行中 probe 锁非空，完成后写入健康值
kubectl -n compassio exec deploy/compassio-redis -- redis-cli --scan --pattern "compassio:deps:*"
```

步骤：
1. 确认后端多 worker（2 个）；
2. 清空 `compassio:deps:llm*` 旧状态，等待一个探活间隔（`LLM_REACHABILITY_INTERVAL_SECONDS`，默认 900s；调试可调短）；
3. 观察 `compassio:deps:llm:probe` 锁：探活期间非空（`TTL` 递减），完成后 `compassio:deps:llm` 写入健康值（"1" 或 "0"）；
4. 看 `compassio_llm_reachability_total`：一个间隔内计数应只 +1，而非 +2（worker 数），证明 `SET NX EX` 单飞生效——抢到锁的 worker 探活，其余复用结果；
5. **异常恢复**：若锁长期残留（TTL 不递减，可能 worker 崩溃），`DEL compassio:deps:llm:probe` 强制重置，下个间隔重新探活。

## 八、运维与监控

```bash
# 进入 Redis（k8s）
kubectl -n compassio exec -it deploy/compassio-redis -- redis-cli

# 基础检查
redis-cli PING                       # 应返回 PONG
redis-cli INFO memory | grep -E "used_memory_human|maxmemory_human|mem_allocator"
redis-cli INFO keyspace              # 各 DB 键数量
redis-cli DBSIZE                     # 当前 DB 键总数

# 键扫描（按模式，排查三类场景）
redis-cli --scan --pattern "compassio:next:*"          # 预取缓存
redis-cli --scan --pattern "compassio:login:fail:*"   # 登录计数
redis-cli --scan --pattern "compassio:deps:*"         # LLM 探活

# 键详情
redis-cli TTL <key>                  # 剩余 TTL（-1=无TTL，-2=不存在）
redis-cli TYPE <key>                 # 类型
redis-cli STRLEN <key>               # 字符串长度

# 内存与淘汰
redis-cli CONFIG GET maxmemory       # 内存上限
redis-cli CONFIG GET maxmemory-policy # 淘汰策略
redis-cli INFO eviction              # 淘汰统计

# 慢日志
redis-cli SLOWLOG GET 10             # 最近 10 条慢命令

# 清空（慎用！会清掉所有业务缓存/计数）
redis-cli FLUSHDB                    # 清当前 DB
```

### 8.1 监控指标

后端通过 `/metrics` 暴露 Prometheus 指标，Prometheus 每 30s 抓取（见 `deploy/k8s/base/04-observability.yaml` 的 ServiceMonitor）。反映 Redis 作用的关键指标：

| 指标 | 类型 | 说明 | 反映的作用 |
| --- | --- | --- | --- |
| `compassio_dependency_up{dependency="redis"}` | Gauge | Redis 探活结果，1=up 0=down | 可用性 |
| `compassio_next_cache_total{result}` | Counter | 预取缓存事件，result=hit/miss/prefetch_written/prefetch_error | 缓存命中 |
| `compassio_next_llm_wait_seconds` | Histogram | 学生在 `/next` 同步等 LLM 的耗时 | 缓存是否消除 LLM 等待 |
| `compassio_adaptive_llm_consulted_total` | Counter | LLM 被实际咨询的次数 | 缓存是否减少 LLM 调用 |

```bash
# 后端指标端点（端口以实际 Service 为准）
kubectl -n compassio port-forward svc/compassio-backend 8080:8080 &
curl -s localhost:8080/metrics | grep -E 'compassio_(dependency_up|next_cache_total|next_llm_wait)'

# 或在 Grafana 查看 Compassio 仪表盘
```

### 8.2 告警规则

`deploy/k8s/base/04-observability.yaml` 中与 Redis / 缓存相关的告警：

| 告警 | 条件 | 含义 |
| --- | --- | --- |
| `CompassioRedisDown` | `compassio_dependency_up{dependency="redis"} == 0` 持续 5m | Redis 不可用，缓存已降级 |
| `CompassioPrefetchIneffective` | miss 占比 >50% 且确有 LLM 咨询且 Redis 正常 | 预取失效，学生在等 LLM |
| `CompassioNextLlmWaitHigh` | `/next` 等 LLM P95 >2s 且样本 ≥5 | 缓存未命中，前台阻塞 |

排查思路：
- `CompassioRedisDown`：先看 Redis Pod 是否存活、内存是否 OOM、网络是否通（见 8.4）；
- `CompassioPrefetchIneffective`：看 `prefetch_error` 是否增长（预取失败）、`prefetch_written` 是否为 0（预取未写入），再查键是否存在；
- `CompassioNextLlmWaitHigh`：看 miss 是否高、预取是否写入，确认缓存未命中导致前台等 LLM。

### 8.3 容量规划

Redis 单实例，`maxmemory=384mb`、`allkeys-lru`。容量关注点：

```bash
# 内存使用
redis-cli INFO memory | grep -E 'used_memory_human|used_memory_peak_human|maxmemory_human'
# 淘汰统计（evicted_keys 持续增长说明内存吃紧）
redis-cli INFO eviction
# 键数量趋势
redis-cli DBSIZE
redis-cli INFO keyspace
```

规划建议：
- **监控内存峰值**：`used_memory_peak_human` 接近 `maxmemory` 时，考虑扩容或调大淘汰窗口；
- **淘汰是正常兜底**：`allkeys-lru` 下内存满会淘汰最久未用键。预取缓存被淘汰可接受（业务有降级）；但登录计数被淘汰会导致限流失效，靠短 TTL（300s）+ 监控兜底；
- **键数量趋势**：`DBSIZE` + `INFO keyspace` 看增长，异常增长可能是 TTL 未生效或键泄漏。

### 8.4 故障排查流程

Redis 故障时三处功能自动降级（见第九章），但仍需尽快恢复。排查流程：

```bash
# 1. 确认 Pod 状态
kubectl -n compassio get pods -l app=compassio-redis
kubectl -n compassio describe pod -l app=compassio-redis | grep -A5 State

# 2. 连通性
kubectl -n compassio exec deploy/compassio-redis -- redis-cli PING

# 3. 内存与 OOM
kubectl -n compassio logs deploy/compassio-redis | grep -iE 'oom|over memory|evict'
kubectl -n compassio exec deploy/compassio-redis -- redis-cli INFO memory | grep used_memory_human

# 4. 慢命令
kubectl -n compassio exec deploy/compassio-redis -- redis-cli SLOWLOG GET 20

# 5. 重启（必要时）
kubectl -n compassio rollout restart deploy/compassio-redis
```

排查顺序：Pod 状态 → 连通性 → 内存/OOM → 慢命令 → 重启。重启后缓存清空，预取会重新预热，登录计数清零（限流重置，可接受）。

## 九、故障与降级

**核心原则：Redis 不可用时，三处功能全部优雅降级，绝不阻断业务。**

| 场景 | Redis 不可用时的行为 | 代码依据 |
| --- | --- | --- |
| 预取缓存 | 回退进程内有界 LRU（500 条，TTL 300s），接口照常 | `next_cache.py` `_local_set`/`_local_pop` |
| 登录限流 | `is_login_locked` 永远返回 False，**宁可不锁也不阻断登录** | `ratelimit.py:37` |
| LLM 探活 | 健康值与名额退化为进程内节流 | `main.py` `_LLM_HEALTH` |

**监控告警**（`deploy/k8s/base/04-observability.yaml`）：
- `CompassioRedisDown`：`compassio_dependency_up{dependency="redis"} == 0`，Redis 不可用告警；
- 预取未命中率 >50% 且确实在等 LLM 时告警（单纯 miss 不告警，规则兜底是正常）。

**排查 Redis 故障**：
```bash
kubectl -n compassio get pods -l app=compassio-redis      # Pod 是否存活
kubectl -n compassio logs deploy/compassio-redis          # 日志
kubectl -n compassio exec deploy/compassio-redis -- redis-cli PING   # 连通性
kubectl -n compassio exec deploy/compassio-redis -- redis-cli INFO memory
```

## 十、Redis 在 LLM 流程中的作用与职责边界

> 一个常见误区：认为"Redis 是内存数据库，所以用它是为了快"。实际上，**决定是否需要 Redis 的是"状态是否需要多 worker 共享"**——单 worker 时进程内变量就够，多 worker（本项目 2 个）才必须用 Redis 做共享介质。"内存快"只是附带优势，不是根本原因。

### 10.1 LLM 推理时，Redis 不参与推理本身

LLM 推理是网络调用（`provider.chat`），走 HTTP 到网关，**Redis 不参与、不加速、不干预**。Redis 管的是推理的"前后"：

| 时机 | Redis 作用 | 代码 |
| --- | --- | --- |
| 推理前（节流去重） | `SET NX EX` 互斥锁，每个间隔只让一个 worker 探活/调用，其余复用——**避免重复推理** | `main.py:_acquire_slot` |
| 推理后（缓存结果） | 把 LLM 推理出的"下一题"存 Redis，后续请求直接读——**避免重复推理 + 共享结果** | `next_cache.py:write_next` |

**核心价值：Redis 减少 LLM 调用次数，而非加速每次调用。** LLM 网络 IO 费时，Redis 的解法是"让 LLM 少被调用"，从而减少费时的 IO。

### 10.2 逐阶段：哪些阶段 Redis 发挥作用

按完整作答流程拆解，PG 与 Redis 各司其职：

| 阶段 | PG | Redis | 说明 |
| --- | --- | --- | --- |
| 选题库、记录答案、LLM 结论 | ✅ | ❌ | 必须持久化，Redis 不碰 |
| 覆盖阶段选题（纯规则） | ❌ | ❌ | 瞬时，都不需要 |
| **检查点 LLM 推理后** | ❌ | ✅ | 预取缓存推理结果 |
| **用户点下一题（命中）** | ❌ | ✅ | 读缓存，避免同步等 LLM |
| **LLM 探活节流** | ❌ | ✅ | `SET NX EX` 锁，避免重复探活 |
| **登录限流** | ❌ | ✅ | 跨 worker 共享失败计数 |

**预取缓存必须用 Redis 的原因**：2 个 worker，用户这次请求打到 worker A，下次可能打到 worker B。预取是 worker A 答完题时异步做的，但用户点"下一题"可能打到 worker B。若用进程内缓存，B 看不到 A 预取的结果，会重新调 LLM——**预取白做，用户又等 2-5 秒**。Redis 让 B 也能读到 A 预取的结果，预取才有意义。

### 10.3 为什么不能全交给 PostgreSQL

PG 与 Redis **职责不同，不能互相替代**：

| | PostgreSQL | Redis |
| --- | --- | --- |
| 本质 | 持久化关系库，磁盘 IO，强一致 | 内存 KV，微秒级，可丢失 |
| 存什么 | 必须持久化：答案、用户、题库、LLM 结论 | 临时可丢：缓存、计数、锁、健康值 |
| 延迟 | ms 级（磁盘+索引） | 微秒级（内存） |
| TTL | 无原生 TTL，需手动清理 | 原生 `EX` 自动过期 |
| 原子操作 | 需事务/锁，较重 | 原生 `INCR`/`SET NX`，轻量 |

**三个场景 PG 干不好的原因：**

1. **预取缓存**：缓存是临时的（300s），PG 存增加负担且更慢；缓存追求低延迟，PG 磁盘 IO 不如内存。
2. **探活节流**：PG 无原生 `SET NX EX` 原子锁，实现复杂；探活是高频低价值状态，用 PG 太重。
3. **限流计数**：每次失败都写 PG 压库；PG 的 INCR 要走事务，Redis 内存原子 INCR 更快；TTL 自动清理。

**职责划分**：**PG 管"必须持久化、不能丢"的；Redis 管"临时、可丢、要跨 worker 共享"的。**

### 10.4 限流的跨 worker 防绕过好处

1. **跨 worker 共享，防绕过**：2 个 worker，若计数放进程内，攻击者可**轮流打两个 worker**，各自计数都没超限从而绕过。Redis 让两个 worker 看到**同一份计数**，绕不过。
2. **原子性**：`INCR + EXPIRE` 同一 pipeline，避免"INCR 成功、EXPIRE 失败"留下无 TTL 键导致永久锁定。
3. **性能**：内存计数，不压 PG。
4. **降级**：Redis 挂了 `is_login_locked` 永远返回 False（放行），宁可不锁也不阻断登录。

## 十一、缓存穿透、击穿、雪崩防护

在三处实现的基础上，本项目对三类缓存风险的防护如下。

### 11.1 缓存穿透 —— 入口校验挡，无空值缓存/布隆

`/next` 的处理顺序（`app/routers/assess.py:201`）：**先查库校验 assessment 存在 + 鉴权，再读缓存**。不存在的 `assessment_id` 在碰缓存前就被拦掉，不进入缓存读取路径。

- ✅ 已做：入口校验（先查库确认 key 存在再读缓存）
- ❌ 未做：空值缓存、布隆过滤器

### 11.2 缓存击穿 —— LLM 探活有 SET NX EX 互斥，`/next` 重算无

**已做**：LLM 探活的 `_acquire_slot`（`SET NX EX`），多 worker 只让一个探活，其余复用——标准互斥锁/单飞。

**缺口**：`/next` 缓存未命中时直接调 `pick_next_item`（`assess.py:228`）重算，**未加单飞**。若某 assessment 预取失败、缓存为空，多个并发 `/next` 会同时回源（甚至打 LLM）。目前靠预取预热规避。

### 11.3 缓存雪崩 —— 多级缓存 + 优雅降级（最成体系）

**主防线**。三处 Redis 调用全部有进程内兜底降级：
- 预取缓存 → 进程内 LRU；
- 登录限流 → 放行（不锁）；
- LLM 探活 → 进程内节流。

配合部署侧：`allkeys-lru` + `maxmemory` 低于容器上限（先淘汰再 OOM）、`CompassioRedisDown` 告警。

**未做**：TTL 无随机抖动（固定 300s，理论同批过期风险）；Redis 单实例无高可用——实际是**用降级兜底而非 Redis 高可用扛雪崩**。

## 十二、总结

| 维度 | 说明 |
| --- | --- |
| **概念定位** | 内存键值库，微秒级、原子操作、原生 TTL；与 PG 互补——PG 管持久化，Redis 管临时共享状态 |
| **核心作用** | 缓存（降延迟）、计数（限流）、互斥（单飞）、共享状态（多 worker 一致） |
| **三项功能** | 预取缓存（性能）、登录限流（安全）、LLM 探活节流（成本/稳定） |
| **解决的问题** | `/next` 秒级延迟 → <20ms；登录爆破；LLM 探活重复调用 |
| **代码核心** | `next_cache.py`、`ratelimit.py`、`main.py`，均带 Redis 失败降级 |
| **场景验证** | 缓存：对比命中/未命中延迟 + 读后即删；限流：爆破至 429 + 跨 worker 计数共享；探活：探活计数只 +1 不随 worker 增长 |
| **运维要点** | `redis-cli` 按模式扫描键、查 TTL/计数/健康值、SLOWLOG、INFO；监控指标与告警见第八章 |
| **降级原则** | Redis 不可用时全部优雅降级，不阻断业务，配 `CompassioRedisDown` 告警 |
| **三防现状** | 穿透靠入口校验；击穿 LLM 探活有互斥、`/next` 有缺口；雪崩靠多级缓存+降级 |

> 一句话：Redis 在 Compassio 是"可选的共享状态层"，承担缓存、计数、互斥三件事，核心价值是**多 worker 共享 + 失败降级**；从概念、作用到三处场景的验证命令与运维监控均有完整对照，三防以雪崩的多级降级最成体系。
