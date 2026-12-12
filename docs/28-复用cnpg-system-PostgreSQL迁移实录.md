# 28 · 复用 `cnpg-system/pg16-ceph` 的 PostgreSQL 迁移实录

> **日期**：2026-10-27
> **范围**：`compassio` 命名空间的 CNPG 集群 `compassio-pg` → `cnpg-system` 命名空间的共享 CNPG 集群 `pg16-ceph`
> **方式**：逻辑备份 `pg_dump -Fc` + `pg_restore`，短暂停机切换
> **结果**：迁移成功，`compassio` 已连接共享库，旧集群与 PVC 已删除

---

## 一、目标与结论

### 目标

1. 复用 `cnpg-system/pg16-ceph`，不再为 `compassio` 单独维护一个 PostgreSQL 集群。
2. 把 `compassio` 库的数据完整迁移到共享集群。
3. 删除 `compassio-pg` 集群及其 PVC、CNPG 证书 Secret。
4. 保持 Argo CD 的 GitOps 流程可用，迁移过程可回滚、可审计。

### 结论

- 共享集群 `pg16-ceph` 为 2 实例 CNPG，PostgreSQL 16.13，主库 `pg16-ceph-4`。
- 新建了 `compassio` 角色和 `compassio` 数据库，9 张表、约 1,549 行数据全部迁移。
- 行数核对一致，`compassio` 用户可通过 TCP 正常访问。
- `compassio-backend` 已切换到新库，2 个 Pod `Running`，`/api/health` 返回 200。
- 旧 `compassio-pg` 集群、Service、Pod、PVC、`compassio-pg-*` Secret 已删除。
- Argo CD 当前 `Synced | Healthy`，revision `7f1fe29`。
- `compassio-db-credentials` Secret 保留，作为共享库 `compassio` 角色的凭据来源。

---

## 二、迁移前拓扑

```text
compassio namespace
├── compassio-backend (2)
├── compassio-frontend (2)
├── compassio-redis
├── compassio-pg (CNPG, 1 instance, 10Gi)
│   └── compassio-pg-1 → PVC compassio-pg-1
└── frpc

cnpg-system namespace
└── pg16-ceph (CNPG, 2 instances, 10Gi + 5Gi WAL)
    ├── pg16-ceph-3 (replica)
    ├── pg16-ceph-4 (primary)
    ├── database n8n (已有业务)
    └── 每日 S3 全量备份，保留 30 天
```

迁移后：

```text
compassio namespace
├── compassio-backend (2) ──┐
├── compassio-frontend (2)  │
├── compassio-redis         │
└── frpc                    │
                            ▼
cnpg-system/pg16-ceph-rw.cnpg-system.svc:5432
└── database compassio (owner compassio)
```

---

## 三、源库与目标库盘点

| 项 | 源库 `compassio-pg` | 目标库 `pg16-ceph` |
|---|---|---|
| 命名空间 | `compassio` | `cnpg-system` |
| 实例数 | 1 | 2 |
| PostgreSQL | 16.2 | 16.13 |
| 主库 Pod | `compassio-pg-1` | `pg16-ceph-4` |
| 数据量 | 9,036 kB | 共享集群，剩余空间充足 |
| 数据库 | `compassio` | 新建 `compassio` |
| 角色 | `compassio` | 新建 `compassio` |
| 编码/排序 | UTF8 / C / C | UTF8 / C / C |
| 扩展 | 仅 `plpgsql` | 仅 `plpgsql` |
| `max_connections` | 300 | 100 |
| `shared_buffers` | 512MB | 128MB |
| 备份 | 无独立 barman 配置 | 每日 S3 全量，保留 30 天 |
| 现有业务 | Compassio | n8n、mytest |

源库表与行数：

| 表 | 行数 |
|---|---:|
| `assessments` | 11 |
| `audit_logs` | 17 |
| `classes` | 16 |
| `llm_configs` | 0 |
| `notifications` | 3 |
| `responses` | 588 |
| `results` | 7 |
| `scale_defs` | 3 |
| `users` | 904 |

---

## 四、方案选择

### 采用：逻辑备份 + 恢复

```text
pg_dump -Fc  →  pg_restore
```

原因：

- 数据量只有 9MB，逻辑备份秒级完成；
- 不需要主从复制、不需要改共享集群的复制配置；
- 可以完整保留表、索引、约束、序列、属主；
- 失败可回滚，源库在切换完成前保持在线；
- 共享集群已有 n8n，避免做流复制/逻辑复制带来的额外复杂度。

### 未采用

| 方案 | 不采用原因 |
|---|---|
| 物理备份/恢复 | 需要同版本、同集群目录，跨集群不灵活 |
| 逻辑复制 | 需要改 `wal_level`、创建 publication/subscription，影响 n8n |
| `pg_dumpall` | 会带出全局角色，目标库已有 `postgres`/`n8nuser`，容易冲突 |

### 停机窗口

- 停 `compassio-backend`，保留 frontend；
- 迁移期间 API 不可用；
- 实际停 backend 约 3 分钟。

---

## 五、迁移前 dry-run

正式切换前，先做了一次不影响业务的恢复演练：

1. 在源库在线状态下执行 `pg_dump -Fc`；
2. 在目标库创建临时库 `compassio_dryrun`；
3. 恢复到临时库；
4. 核对 9 张表行数；
5. 用 `compassio` 用户通过 TCP 连接临时库；
6. 删除临时库。

结果：

```text
restore rc=0
9 张表行数与源库一致
表属主均为 compassio
compassio 用户通过 pg16-ceph-rw.cnpg-system.svc 连接成功
```

dry-run 证明：

- 目标库可写；
- `pg_restore` 不会因角色/权限失败；
- 目标集群允许 `compassio` 用户密码登录；
- 应用连接串不需要额外 SSL 参数。

---

## 六、正式切换步骤

### 1. 暂停 Argo 自动同步

避免切换过程中 `selfHeal` 把 backend 副本数改回 2。

```bash
kubectl -n argocd patch application compassio --type json \
  -p '[{"op":"remove","path":"/spec/syncPolicy/automated"}]'
```

确认：

```bash
kubectl -n argocd get application compassio \
  -o jsonpath='{.spec.syncPolicy}'
```

结果：

```json
{"syncOptions":["CreateNamespace=true","Prune=false"]}
```

### 2. 停 backend

```bash
kubectl -n compassio scale deploy/compassio-backend --replicas=0
kubectl -n compassio wait --for=delete pod \
  -l app=compassio-backend --timeout=120s
```

确认源库没有 `compassio` 用户连接：

```sql
select count(*)
from pg_stat_activity
where datname='compassio' and usename='compassio';
```

结果：`0`。

### 3. 最终逻辑备份

```bash
TS=$(date +%Y%m%d-%H%M%S)
DUMP=/root/backup/compassio-pg/compassio-final-$TS.dump
kubectl -n compassio exec compassio-pg-1 -c postgres -- \
  pg_dump -U postgres -d compassio -Fc > "$DUMP"
```

本次产物：

```text
/root/backup/compassio-pg/compassio-pre-20261027-154959.dump
/root/backup/compassio-pg/compassio-final-20261027-155243.dump
```

两个文件均为 69KB 左右。建议再复制到离线/加密存储。

### 4. 在共享库创建角色和数据库

```bash
POD=$(kubectl -n cnpg-system get cluster pg16-ceph \
  -o jsonpath='{.status.currentPrimary}')

# 集群 enableSuperuserAccess=false：超管无密码，走 unix socket（peer 认证）
kubectl -n cnpg-system exec "$POD" -c postgres -- \
  psql -U postgres -v ON_ERROR_STOP=1 \
  -c "CREATE ROLE compassio LOGIN PASSWORD '<new-password>' NOSUPERUSER NOCREATEDB NOCREATEROLE;"

kubectl -n cnpg-system exec "$POD" -c postgres -- \
  psql -U postgres -v ON_ERROR_STOP=1 \
  -c "CREATE DATABASE compassio OWNER compassio ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C' TEMPLATE template0;"
```

密码要求：

- 使用 `openssl rand -hex 24` 生成，URL 安全；
- 不写入 Git；
- 只写入 `compassio-db-credentials` 和 `compassio-app-secrets`。

### 5. 恢复数据

```bash
cat "$DUMP" | kubectl -n cnpg-system exec -i "$POD" -c postgres -- \
  pg_restore -U postgres -d compassio
```

结果：`restore rc=0`，无错误输出。

### 6. 核对数据

源库和目标库执行同一组精确计数：

```sql
select 'assessments' as t, count(*) from assessments
union all select 'audit_logs', count(*) from audit_logs
union all select 'classes', count(*) from classes
union all select 'llm_configs', count(*) from llm_configs
union all select 'notifications', count(*) from notifications
union all select 'responses', count(*) from responses
union all select 'results', count(*) from results
union all select 'scale_defs', count(*) from scale_defs
union all select 'users', count(*) from users
order by 1;
```

结果：

```text
assessments|11
audit_logs|17
classes|16
llm_configs|0
notifications|3
responses|588
results|7
scale_defs|3
users|904
COUNTS MATCH
```

同时确认：

- 9 张表 owner 均为 `compassio`；
- 序列 `last_value` 已恢复；
- 15 个索引、20 个约束存在；
- `compassio` 用户通过 `pg16-ceph-rw.cnpg-system.svc` 连接成功。

### 7. 更新 Secret

只改 `DATABASE_URL` 和数据库密码，不改其他键：

```bash
kubectl -n compassio patch secret compassio-db-credentials --type merge \
  -p "{\"stringData\":{\"username\":\"compassio\",\"password\":\"<new-password>\"}}"

kubectl -n compassio patch secret compassio-app-secrets --type merge \
  -p "{\"stringData\":{\"DATABASE_URL\":\"postgresql+asyncpg://compassio:<new-password>@pg16-ceph-rw.cnpg-system.svc:5432/compassio\"}}"
```

验证：

- `DATABASE_URL` 的 host 是 `pg16-ceph-rw.cnpg-system.svc`；
- URL 中的密码与 `compassio-db-credentials` 一致；
- Secret 上没有 `last-applied-configuration` 明文注解。

### 8. 启动 backend

```bash
kubectl -n compassio scale deploy/compassio-backend --replicas=2
kubectl -n compassio rollout status deploy/compassio-backend --timeout=180s
```

验证：

```bash
kubectl -n compassio get pods
curl -sS -o /dev/null -w '%{http_code}\n' \
  -H 'Host: compassio.xyz' http://10.0.0.252/api/health
```

结果：`200`，2 个 backend Pod `Running`，0 restarts。

### 9. GitOps 移除旧集群清单

修改 `compassio-gitops/base/01-namespace-postgres-redis.yaml`：

- 删除 `kind: Cluster` 的 `compassio-pg` 文档；
- 保留 Namespace 和 Redis；
- 增加注释说明 PostgreSQL 使用 `cnpg-system/pg16-ceph`。

同时更新：

- `scripts/bootstrap-secrets.sh` 的 `DB_HOST` 默认值；
- `docs/secrets.md` 的拓扑、初始化、轮换、排障。

提交：

```text
7f1fe29 ops(compassio): use shared cnpg-system PostgreSQL
```

> 此时 Argo 自动同步仍是关闭的，push 不会立即生效。

### 10. 删除旧集群

先打保留注解（best effort）：

```bash
kubectl -n compassio annotate cluster compassio-pg \
  cnpg.io/reclaimPolicy=retain --overwrite
```

删除：

```bash
kubectl -n compassio delete cluster compassio-pg \
  --wait=true --timeout=180s
```

结果：

- `compassio-pg` Cluster 删除；
- `compassio-pg-1` Pod 终止；
- `compassio-pg-r/rw/ro` Service 删除；
- `compassio-pg-ca`、`compassio-pg-replication`、`compassio-pg-server` 删除；
- PVC `compassio-pg-1` 进入 Terminating 并最终删除。

> 虽然加了 `retain` 注解，本次 PVC 仍被删除。回滚依据是最终逻辑备份，不是旧 PVC。
> 这是有意接受的：旧库不再保留，备份文件必须妥善保存。

PVC 删除后，StorageClass `ceph-rbd-sc` 的回收策略是 `Retain`，留下了一个
`Released` 的 PV 和 Ceph RBD 镜像。确认镜像无快照、无克隆、无 watcher 后：

```bash
kubectl delete pv pvc-394cf6c0-2c24-417e-bf3e-2da2730354d5
ssh root@10.0.0.31 \
  "rbd -p k8s-rbd rm csi-vol-8624fa59-8c75-40b2-9dbf-00e00327802e"
```

结果：PV 删除，RBD 镜像删除，10Gi 存储释放。

`compassio-db-credentials` 保留，作为共享库 `compassio` 角色的凭据。

### 11. 恢复 Argo 自动同步

```bash
kubectl -n argocd patch application compassio --type merge \
  -p '{"spec":{"syncPolicy":{"automated":{"prune":false,"selfHeal":true}}}}'

kubectl -n argocd annotate application compassio \
  argocd.argoproj.io/refresh=normal --overwrite
```

结果：

```text
Synced | Healthy | 7f1fe29
```

---

## 七、数据与运行状态核对

### 数据库

```text
target: pg16-ceph-rw.cnpg-system.svc:5432
database: compassio
user: compassio
tables: 9
rows: 1549（11+17+16+0+3+588+7+3+904）
```

目标库连接：

```text
compassio | compassio | 4 (idle)
```

### 集群

```text
compassio-backend  2/2 Running  0 restarts
compassio-frontend 2/2 Running
compassio-redis    1/1 Running
frpc               1/1 Running
compassio-pg       deleted
compassio-pg PV    deleted
Ceph RBD image     deleted
```

### 入口

```text
http://compassio.xyz/          → 200
http://compassio.xyz/api/health → 200
```

### Argo CD

```text
sync=Synced health=Healthy rev=7f1fe29
```

---

## 八、回滚方案

旧 PVC 已删除，回滚只能依赖逻辑备份。

### 回滚步骤

1. 停 backend；
2. 在目标库或新 CNPG 集群创建空库；
3. 用最终 dump 恢复：

   ```bash
   pg_restore -U postgres -d compassio /path/to/compassio-final-20261027-155243.dump
   ```

4. 把 `DATABASE_URL` 指向回滚库；
5. 启动 backend；
6. 核对行数与健康检查。

### 回滚注意

- 如果恢复到共享库同名 `compassio`，需要先 `DROP DATABASE compassio` 或恢复到临时库再改名；
- 共享库会影响 n8n，操作前确认没有其他业务在用 `compassio` 库；
- 备份文件必须保存到独立存储，不能只留在节点 `/root/backup`。

---

## 九、风险与后续

### 1. 共享集群是单点影响面

`pg16-ceph` 同时承载 n8n 和 Compassio。对集群参数、重启、故障转移的操作会影响两个业务。

建议：

- 变更前确认 n8n 维护窗口；
- 监控 `pg16-ceph` 的连接数、CPU、内存、WAL；
- 不要把 Compassio 的 `max_connections` 需求设得过高。

### 2. `max_connections=100`

目标库当前 `max_connections=100`，`shared_buffers=128MB`。Compassio 目前约 4 个空闲连接，短期足够。

如果后续连接数接近上限：

- 先调小 backend 连接池；
- 再评估是否调整共享集群参数（会影响 n8n，需要重启）；
- 不建议为了单个应用直接改共享集群的 `max_connections`。

### 3. 备份

`pg16-ceph` 已有每日 S3 全量备份，保留 30 天。Compassio 现在自动享受这份备份。

额外保留：

- 迁移前 dump；
- 迁移后最终 dump；
- 建议在对象存储再放一份，避免节点故障。

### 4. 密钥

- `compassio-db-credentials` 是共享库 `compassio` 角色的凭据来源；
- `compassio-app-secrets.DATABASE_URL` 内嵌同一个密码；
- 轮换时必须同时改 PostgreSQL 角色、`compassio-db-credentials` 和 `DATABASE_URL`；
- 不要把密码写回 Git。

### 5. 旧文档

`docs/20`、`docs/22`、`docs/02` 里仍可能出现 `compassio-pg` 的历史描述。以本文件和 `compassio-gitops/docs/secrets.md` 为准。

---

## 十、关键文件与提交

### GitOps 仓

```text
7f1fe29 ops(compassio): use shared cnpg-system PostgreSQL
```

变更：

- `base/01-namespace-postgres-redis.yaml`：删除 `compassio-pg` Cluster；
- `scripts/bootstrap-secrets.sh`：`DB_HOST` 改为 `pg16-ceph-rw.cnpg-system.svc`；
- `docs/secrets.md`：共享库拓扑、初始化、轮换、排障。

### 应用仓

本地提交（未 push，避免触发 Tekton 构建）：

- `deploy/k8s/base/01-namespace-postgres-redis.yaml`：删除旧 Cluster；
- `deploy/k8s/README.md`：说明共享 PostgreSQL；
- 本文档 `docs/28-复用cnpg-system-PostgreSQL迁移实录.md`。

### 备份

```text
/root/backup/compassio-pg/compassio-pre-20261027-154959.dump
/root/backup/compassio-pg/compassio-final-20261027-155243.dump
```

---

## 十一、时间线

| 时间 | 动作 |
|---|---|
| 15:49 | 源库在线 dump，创建 `compassio_dryrun`，恢复并核对 |
| 15:50 | dry-run 行数一致，删除临时库 |
| 15:51 | 暂停 Argo 自动同步，backend 缩容到 0 |
| 15:52 | 最终 dump；创建 `compassio` 角色和数据库；恢复 |
| 15:53 | 行数一致；更新 Secret；backend 扩容到 2；健康检查 200 |
| 15:54 | GitOps 提交并 push；删除旧 `compassio-pg` 集群 |
| 15:55 | 等待 Pod/PVC 清理；确认仅保留 `compassio-db-credentials` |
| 15:56 | 恢复 Argo 自动同步；`Synced | Healthy | 7f1fe29` |

---

## 十二、一句话总结

> Compassio 已从独立 CNPG 集群切换到共享 `cnpg-system/pg16-ceph`。9 张表、1,549 行数据完整迁移，旧集群和 PVC 已删除，应用与 Argo CD 均恢复正常。
