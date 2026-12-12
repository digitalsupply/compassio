# 29 · Compassio PostgreSQL 连接命令与密码轮换

> **日期**：2026-10-27
> **适用对象**：`compassio` 数据库（共享 CNPG 集群 `cnpg-system/pg16-ceph`）
> **原则**：密码不写进命令行、不写进 Git、不贴到聊天/Issue/CI 日志

---

## 一、有问题的命令

```bash
kubectl -n cnpg-system exec pg16-ceph-4 -c postgres -- \
  env PGPASSWORD=<password> psql \
  -h pg16-ceph-rw.cnpg-system.svc \
  -U compassio -d compassio
```

这条命令“能跑”，但不推荐，主要问题如下。

---

## 二、问题清单

| # | 问题 | 后果 | 修正 |
|---|---|---|---|
| 1 | 密码明文写在命令里 | 进入 shell history、Kubernetes 审计日志、Pod 进程参数、聊天记录 | 从 Secret 读取，或让 psql 交互式提示 |
| 2 | 缺少 `-i` / `-t` | 交互式 psql 读不到 stdin，可能直接退出；没有 TTY 时提示异常 | 交互式加 `-it`；一次性 SQL 用 `-i -c` |
| 3 | 硬编码 `pg16-ceph-4` | CNPG 故障转移后主库会变，命令连到旧 Pod | 动态取 `.status.currentPrimary` |
| 4 | 在主库 Pod 里又连 `-rw` Service | 多一层 Service/DNS 依赖，绕回自己 | 主库 Pod 内用 `-h 127.0.0.1`；其他 Pod 才用 `-rw` |
| 5 | 没有 `-c` | 默认进入交互模式，非 TTY 环境可能挂起或立即退出 | 一次性检查加 `-c 'select ...'` |
| 6 | `PGPASSWORD` 放在 `env` 参数里 | 密码仍会出现在 Pod 进程环境和审计日志 | 交互式输入，或使用短生命周期变量 |
| 7 | 密码已出现在聊天/终端 | 按泄露处理，必须轮换 | 执行本文第四节 |

> 如果这条命令里的密码是当前真实密码，请**立即轮换**，不要只删除命令历史。

---

## 三、推荐命令

### 3.1 交互式连接（推荐）

不把密码写在命令里，由 psql 提示输入。

```bash
POD=$(kubectl -n cnpg-system get cluster pg16-ceph \
  -o jsonpath='{.status.currentPrimary}')

kubectl -n cnpg-system exec -it "$POD" -c postgres -- \
  psql -h 127.0.0.1 -U compassio -d compassio
```

执行后：

```text
Password:
```

此时输入 `compassio` 用户的密码。密码不会进入 shell history。

---

### 3.2 非交互式执行单条 SQL

从 Secret 取密码，不手写：

```bash
PASS=$(kubectl -n compassio get secret compassio-db-credentials \
  -o jsonpath='{.data.password}' | base64 -d)

POD=$(kubectl -n cnpg-system get cluster pg16-ceph \
  -o jsonpath='{.status.currentPrimary}')

kubectl -n cnpg-system exec -i "$POD" -c postgres -- \
  env PGPASSWORD="$PASS" psql \
  -h 127.0.0.1 -U compassio -d compassio \
  -c 'select current_user, current_database();'
```

说明：

- `-i` 转发 stdin，`-c` 执行一条 SQL 后退出；
- `PGPASSWORD` 只在这次 `psql` 进程里有效；
- 密码仍可能出现在 Pod 进程环境，但不会进入 shell history。

---

### 3.3 从其他 Pod 连接

跨 Pod / 跨命名空间时，使用 Service：

```bash
PASS=$(kubectl -n compassio get secret compassio-db-credentials \
  -o jsonpath='{.data.password}' | base64 -d)

kubectl -n compassio exec -i deploy/compassio-backend -- \
  env PGPASSWORD="$PASS" psql \
  -h pg16-ceph-rw.cnpg-system.svc \
  -U compassio -d compassio \
  -c 'select current_user, current_database();'
```

前提：backend 镜像里要有 `psql`。如果没有，改用 3.1 / 3.2。

---

### 3.4 只取密码，不连接

```bash
kubectl -n compassio get secret compassio-db-credentials \
  -o jsonpath='{.data.password}' | base64 -d; echo
```

注意：这会直接打印密码，仅在可信终端使用，避免录屏、共享屏幕和日志采集。

---

## 四、密码轮换

### 4.1 生成新密码

```bash
NEW_DB_PASS="$(openssl rand -hex 24)"
```

使用十六进制，避免 URL 转义问题。

### 4.2 修改 PostgreSQL 角色密码

```bash
POD=$(kubectl -n cnpg-system get cluster pg16-ceph \
  -o jsonpath='{.status.currentPrimary}')

# 超管走 unix socket（peer 认证）；集群 enableSuperuserAccess=false，无密码可传
kubectl -n cnpg-system exec -i "$POD" -c postgres -- \
  psql -U postgres -v ON_ERROR_STOP=1 \
  -c "ALTER ROLE compassio WITH PASSWORD '$NEW_DB_PASS';"
```

> 这条命令会把密码展开后传给 psql，可能出现在进程参数中。  
> 更稳妥的方式是进入交互式 psql 后手动执行 `ALTER ROLE`，不让密码出现在命令行。

### 4.3 更新两个 Secret

```bash
kubectl -n compassio patch secret compassio-db-credentials --type merge \
  -p "{\"stringData\":{\"username\":\"compassio\",\"password\":\"$NEW_DB_PASS\"}}"

kubectl -n compassio patch secret compassio-app-secrets --type merge \
  -p "{\"stringData\":{\"DATABASE_URL\":\"postgresql+asyncpg://compassio:$NEW_DB_PASS@pg16-ceph-rw.cnpg-system.svc:5432/compassio\"}}"
```

### 4.4 重启 backend

```bash
kubectl -n compassio rollout restart deploy/compassio-backend
kubectl -n compassio rollout status deploy/compassio-backend --timeout=180s
```

### 4.5 验证

```bash
# 1. URL 和 Secret 一致
python3 - <<'PY'
import base64, json, subprocess, urllib.parse
app=json.loads(subprocess.check_output(["kubectl","-n","compassio","get","secret","compassio-app-secrets","-o","json"]))
url=urllib.parse.urlparse(base64.b64decode(app["data"]["DATABASE_URL"]).decode())
db=json.loads(subprocess.check_output(["kubectl","-n","compassio","get","secret","compassio-db-credentials","-o","json"]))
pw=base64.b64decode(db["data"]["password"]).decode()
print("url_password_matches_db_secret=", url.password == pw)
PY

# 2. 登录测试
PASS=$(kubectl -n compassio get secret compassio-db-credentials \
  -o jsonpath='{.data.password}' | base64 -d)
POD=$(kubectl -n cnpg-system get cluster pg16-ceph \
  -o jsonpath='{.status.currentPrimary}')

kubectl -n cnpg-system exec -i "$POD" -c postgres -- \
  env PGPASSWORD="$PASS" psql \
  -h 127.0.0.1 -U compassio -d compassio \
  -c 'select current_user, current_database();'

# 3. 应用健康
curl -sS -o /dev/null -w '%{http_code}\n' \
  -H 'Host: compassio.xyz' http://10.0.0.252/api/health
```

---

## 五、安全注意事项

1. **不要把密码写进命令、Git、Issue、聊天、CI 日志。**
2. 密码只保留在：
   - `compassio-db-credentials` 的 `password`；
   - `compassio-app-secrets` 的 `DATABASE_URL`。
3. 终端取密码后，建议直接存入密码管理器。
4. 如果密码曾经出现在聊天/录屏/日志中，按泄露处理并轮换。
5. 不要复用 `postgres` 超级用户密码；应用只用 `compassio` 普通角色。
6. 不要给 `compassio` 角色 `SUPERUSER` / `CREATEDB` / `CREATEROLE`。
7. 共享集群 `pg16-ceph` 同时承载 n8n，数据库操作避免影响其他业务。

---

## 六、常见报错

| 报错 | 原因 | 处理 |
|---|---|---|
| `password authentication failed` | 密码不对或 Secret/URL 不一致 | 从 Secret 取密码，按第 4 节轮换 |
| `could not translate host name` | DNS 不通 | 主库 Pod 内用 `127.0.0.1`；跨 Pod 用 `pg16-ceph-rw.cnpg-system.svc` |
| 命令没反应 / 立即退出 | 缺 `-it` 或 `-i` | 交互式加 `-it`，一次性 SQL 加 `-i -c` |
| `no pg_hba.conf entry` | 目标集群认证规则不允许 | 检查 CNPG `pg_hba`，不要直接改配置 |
| `FATAL: role "compassio" does not exist` | 共享库角色未创建 | 按 `docs/secrets.md` 第 3 节创建 |
| `database "compassio" does not exist` | 共享库数据库未创建 | 同上 |
| 连接到了旧主库 | 硬编码 Pod 名 | 用 `.status.currentPrimary` 动态取 |

---

## 七、相关文档

- `docs/28-复用cnpg-system-PostgreSQL迁移实录.md`
- `compassio-gitops/docs/secrets.md`
- `compassio-gitops/scripts/bootstrap-secrets.sh`

---

## 八、一句话总结

> 命令本身能跑，但密码不能写在命令行里；交互式用 `-it` 让 psql 提示输入，非交互式从 Secret 取密码并用 `-i -c`，主库 Pod 内优先连 `127.0.0.1`。如果密码已经暴露，先轮换，再谈命令优化。
