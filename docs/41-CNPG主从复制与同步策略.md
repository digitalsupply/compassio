# 41 · CNPG 主从复制与同步策略

> 结合 Compassio 实际环境（CNPG `pg16-ceph` 集群）讲解主从复制的本质、异步/同步的取舍，以及生产上如何平衡一致性与延迟。
> 与 [`docs/34-主库故障切换流程与RTO分析.md`](34-主库故障切换流程与RTO分析.md) 配套：34 讲切换流程与 RTO，本文档讲复制模式与同步策略。

## 一、当时的情况

### 1. 集群现状

| 项 | 实际值 |
| --- | --- |
| 组件 | CloudNativePG（CNPG）1.30.1 |
| 集群 CR | `cnpg-system/pg16-ceph`，2 实例 |
| 2026-12-11 实测主库 | `pg16-ceph-4`（10.244.4.32） |
| 2026-12-11 实测从库 | `pg16-ceph-3`（10.244.5.166） |
| 复制方式 | PostgreSQL 流复制，**异步** |
| CR 配置 | `syncReplication=null`、`minSyncReplicas=0` |
| 服务 | `pg16-ceph-rw`（主库）、`pg16-ceph-ro`（从库）、`pg16-ceph-r`（主从） |
| 存储 | Ceph RBD `ceph-rbd-sc`，每实例 10Gi 数据 + 5Gi WAL |
| 归档/备份 | `ContinuousArchiving=True`、`LastBackupSucceeded=True`，WAL 归档到 `pg16-ceph-store`，每日全量备份 |

> 注意：`docs/34` 记录的是 2026-10-27 切换后的状态（当时主库为 `pg16-ceph-3`）。主从角色会随切换变化，实际以 `kubectl cnpg status` / `pg_stat_replication` 实测为准。

### 2. 复制的实际表现

主库 `pg16-ceph-4` 上：

```sql
select usename, application_name, client_addr, state, sync_state, sync_priority, replay_lsn_lag
from pg_stat_replication;
```

结果：

```text
streaming_replica | pg16-ceph-3 | 10.244.5.166 | streaming | async | 0 | 0
```

从库 `pg16-ceph-3` 上：

```sql
select status, slot_name, sender_host, latest_end_lsn from pg_stat_wal_receiver;
```

结果：

```text
streaming | _cnpg_pg16_ceph_3 | pg16-ceph-rw | 1D/AC000110
```

说明：

- 复制连接走 `pg16-ceph-rw` Service，使用 `streaming_replica` 账号和 TLS（`verify-ca`）；
- 当前从库已追平（`replay_lsn_lag=0`、`latest_end_lsn` 与主库发送位置一致）；
- 但这是**异步复制**：主库提交时并不等待从库确认。

## 二、主要概念与原理

### 1. 流复制（streaming replication）

主库生成 WAL（预写日志），从库通过复制连接接收 WAL，并按顺序应用：

```text
主库：写事务 -> 生成 WAL -> 本地提交
                              │
                              ▼
从库：接收 WAL -> 应用 -> 处于 recovery，只读
```

CNPG 负责：

- 创建主/从 Pod 与 PVC；
- 生成复制配置（`primary_conninfo`、`primary_slot_name`、TLS）；
- 监控复制健康；
- 故障时选主、提升、`pg_rewind`；
- WAL 归档与备份。

### 2. 异步 vs 同步

| 模式 | 主库行为 | 从库行为 | 一致性 | 写延迟 | 风险 |
| --- | --- | --- | --- | --- | --- |
| **异步（当前）** | 本地提交，不等从库 | 尽力追 WAL | 最终一致，有滞后 | 低 | 主库宕机时，未复制/未归档 WAL 可能丢，RPO > 0 |
| **同步（可选）** | 等待从库确认 | 收到 WAL 并回复 | 已提交事务 RPO≈0 | 高 | 同步从库不可用时，写入可能阻塞/失败 |

### 3. `synchronous_commit` 不是只有开/关

PostgreSQL 的 `synchronous_commit` 有多个级别：

| 模式 | 主库等待什么 | 延迟 | 一致性 |
| --- | --- | --- | --- |
| `off` / `local` | 不等待从库 | 最低 | 可能丢已提交 WAL |
| `remote_write` | 等从库把 WAL 写到本地磁盘，不等 replay | 中 | 已提交 WAL 已到从库磁盘，RPO≈0 |
| `remote_apply` | 等从库应用/提交 | 最高 | 最强一致 |
| `on` | 默认同步等待 | 高 | 强一致 |

**生产折中常用 `remote_write`**：

- 不需要等从库 replay，延迟比 `on` 低；
- 已提交 WAL 已经落到从库磁盘，主库故障后提升从库不会丢已提交事务；
- 从库故障时，主库只需要等 WAL 落盘，不需要等 replay。

### 4. `synchronous_standby_names` 与优先级

同步复制不是“等所有从库”，而是可以配置优先级：

```sql
ALTER SYSTEM SET synchronous_standby_names =
  'FIRST 1 (pg16-ceph-3) ANY 2 (pg16-ceph-5, pg16-ceph-6)';
```

含义：

- 优先等最近的从库 `pg16-ceph-3`；
- 或者等任意 2 个从库。

这样：

- 一个从库故障，另一个还能满足 `ANY 2` 或 `FIRST 1`；
- 写入延迟受“最快可用从库”控制；
- RPO 仍然接近 0。

### 5. WAL 归档与 PITR

异步复制下，是否“真丢”取决于 WAL 是否已归档：

```text
主库已提交、WAL 已生成
  ├─ 已归档到对象存储 -> 可 PITR 恢复，只是恢复点回退
  └─ 未归档、仍在主库本地 pg_wal -> 通常就丢了
```

所以异步复制的 RPO 不是“随便丢”，而是：

```text
RPO = 最大未归档 WAL 窗口
```

只要归档间隔短、`wal_keep_size` 合理、对象存储可靠，实际丢失窗口可以压到很小。

### 6. 故障切换与 `pg_rewind`

主库故障时：

1. CNPG Operator 检测主库不可用；
2. 从 WAL 最全的副本中选主提升；
3. 若提升的副本曾滞后，执行 **`pg_rewind`**：利用 WAL 归档，把新主库回退到与旧主库/其他副本的最后共同点，避免数据分叉；
4. 其他副本重新挂到新主库的复制槽；
5. 应用继续连 `pg16-ceph-rw` Service，自动指向新主库。

关键：`pg_rewind` 依赖 **WAL 归档可用**，所以 CNPG 状态里的 `ContinuousArchiving=True` 很重要。

## 三、踩坑点

1. **异步复制有数据丢失窗口**
   主库宕机时，已提交但未复制且未归档的 WAL 会丢，RPO > 0。

2. **同步复制会拖写入**
   `syncReplication=true` 后，同步从库不可用会放大写延迟甚至写入失败；`minSyncReplicas` 要与副本数匹配。

3. **单从库同步风险高**
   1 主 1 从开同步，等于把可用性绑死在唯一从库上：从库故障，主库写入就阻塞。

4. **同步副本同故障域**
   同步从库若和主库同节点/同机架/同存储后端，一次故障可能同时挂掉，同步保护失效。

5. **纯 `on` 延迟过高**
   生产优先用 `remote_write`，而不是一刀切 `on`。

6. **归档失败则异步兜底失效**
   异步场景下，如果 WAL 未归档，PITR 也救不了未复制窗口。

7. **应用无事务级控制**
   不能区分普通写入和关键写入，就难以混合异步/同步。

## 四、修复关键 / 生产做法

### 1. 默认异步，关键事务同步

普通高吞吐写入保持异步；关键事务单独开同步：

```sql
-- 普通高吞吐写入
SET LOCAL synchronous_commit = off;
INSERT INTO events(...) VALUES (...);

-- 关键事务
SET LOCAL synchronous_commit = on;
BEGIN;
UPDATE accounts ...;
INSERT INTO ledger ...;
COMMIT;
```

`SET LOCAL` 只在当前事务内生效。前提是应用能区分关键事务。

### 2. 多副本 + 优先级，避免单从库拖死写入

至少 3 个实例（1 主 2 从），并配置优先级：

```sql
ALTER SYSTEM SET synchronous_standby_names =
  'FIRST 1 (pg16-ceph-3) ANY 2 (pg16-ceph-5, pg16-ceph-6)';
```

CNPG 对应配置：

```yaml
spec:
  instances: 3
  syncReplication: true
  minSyncReplicas: 1
```

`minSyncReplicas=1` 表示至少等 1 个从库确认；实例数越多，可用性越好。

### 3. `remote_write` 折中

在 CR 里设置默认 `synchronous_commit`：

```yaml
spec:
  postgresql:
    configuration:
      synchronous_commit: "remote_write"
```

配合 `syncReplication: true`、`minSyncReplicas: 1`：

- RPO≈0；
- 比纯 `on` 延迟低；
- 不需要等从库 replay。

### 4. 异步场景用 WAL 归档 + PITR 兜底

保持异步，但：

- 缩短归档间隔；
- 合理设置 `wal_keep_size`；
- 保证对象存储可靠；
- 故障后用 PITR 恢复，把“丢”变成“恢复点回退”。

### 5. 同步副本放不同故障域

把同步从库放在不同节点、不同机架、不同可用区、不同存储后端，避免与主库共故障。

### 6. CNPG 配置建议

| 场景 | 建议 |
| --- | --- |
| 1 主 1 从，普通业务 | 保持异步 + 现有 WAL 归档/备份；不要直接开同步 |
| 1 主 1 从，关键数据 | 先扩到 3 实例，再开同步；否则同步从库故障会拖死写入 |
| 强一致 + 可控延迟 | `instances: 3`、`syncReplication: true`、`minSyncReplicas: 1`、`synchronous_commit: remote_write` |
| 高吞吐 + 可容忍小损失 | 保持异步，缩短归档间隔，WAL 归档 + PITR 兜底 |
| 业务分级 | 默认异步，关键事务 `SET LOCAL synchronous_commit = on` |

## 五、验证命令

```bash
# CNPG 集群与 Pod
kubectl -n cnpg-system get clusters.postgresql.cnpg.io/pg16-ceph -o yaml
kubectl -n cnpg-system get pods -l cnpg.io/cluster=pg16-ceph -o wide

# 读写服务
kubectl -n cnpg-system get svc pg16-ceph-rw pg16-ceph-ro pg16-ceph-r

# 主库复制状态（密码从 pg-superuser-secret 取，不要打印）
kubectl -n cnpg-system exec -i pg16-ceph-4 -c postgres -- sh -c \
  "PGPASSWORD='<password>' psql -U '<user>' -d postgres -c \
  'select usename, application_name, client_addr, state, sync_state, sync_priority, replay_lsn_lag from pg_stat_replication'"

# 从库接收状态
kubectl -n cnpg-system exec -i pg16-ceph-3 -c postgres -- sh -c \
  "PGPASSWORD='<password>' psql -U '<user>' -d postgres -c \
  'select status, slot_name, sender_host, latest_end_lsn from pg_stat_wal_receiver'"

# 同步策略
kubectl -n cnpg-system exec -i pg16-ceph-4 -c postgres -- sh -c \
  "PGPASSWORD='<password>' psql -U '<user>' -d postgres -c 'show synchronous_standby_names' -c 'show synchronous_commit'"

# 归档与备份
kubectl -n cnpg-system get objectstores.barmancloud.cnpg.io
kubectl -n cnpg-system get backups.postgresql.cnpg.io
```

## 六、总结

| 方案 | RPO | 写延迟 | 可用性 | 适用场景 |
| --- | --- | --- | --- | --- |
| 异步 + WAL 归档/PITR | 小，非 0 | 低 | 高 | 高吞吐、容忍小损失 |
| 同步 `on` | ≈0 | 高 | 受从库影响 | 强一致、低并发 |
| 同步 `remote_write` | ≈0 | 中 | 多副本更好 | 强一致、可接受中延迟 |
| 混合 per-transaction | 关键 0，普通小 | 普通低 | 高 | 业务分级 |

**生产推荐组合**：多副本 + `remote_write` + 关键事务同步 + WAL 归档/PITR。

- 普通写入走异步，保证吞吐；
- 关键事务走同步，保证不丢；
- 多副本保证同步从库故障时仍有可用确认点；
- WAL 归档/PITR 作为异步场景和恢复兜底。

## 七、与 `docs/34` 的关系

- `docs/34`：主库故障切换流程、RTO 分析、连接池加固。
- 本文档：主从复制本质、异步/同步取舍、`synchronous_commit` 模式、生产同步策略。
- 两者一起看：切换流程负责“主库挂了怎么切”，本文档负责“复制到从库的数据有多少、会不会丢、要不要同步”。

## 延伸阅读

- [`docs/42-Harbor异步复制与镜像同步策略.md`](42-Harbor异步复制与镜像同步策略.md) — Harbor 镜像仓库复制的异步本质、丢镜像风险、强制同步代价。与数据库复制（本文档）同属“异步 vs 同步”取舍，统一原则：默认异步保吞吐，关键数据按需强一致，配合监控与兜底。
