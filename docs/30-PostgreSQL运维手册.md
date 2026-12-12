# 30 · PostgreSQL 运维手册（SRE / DevOps）

> **日期**：2026-10-27
> **范围**：`cnpg-system/pg16-ceph` 共享 CNPG 集群，以及 `compassio`、`n8n` 两个业务库
> **原则**：命令可复制，但密码不写进命令行、不进 Git、不贴聊天/Issue/CI 日志
> **现网依据**：CloudNativePG Operator `1.30.1`，PostgreSQL `16.15`（2026-12-09 集群实测核对）

---

## 0. 现网速查

| 项 | 当前值 |
|---|---|
| CNPG Cluster | `cnpg-system/pg16-ceph` |
| 实例数 | 2 |
| 主库 | `pg16-ceph-4`（worker02） |
| 备库 | `pg16-ceph-3`（worker01） |
| 复制方式 | streaming，**async**（`maxSyncReplicas=0`） |
| 读写 Service | `pg16-ceph-rw.cnpg-system.svc:5432` |
| 只读 Service | `pg16-ceph-ro.cnpg-system.svc:5432` |
| 任意实例 Service | `pg16-ceph-r.cnpg-system.svc:5432` |
| Compassio 库 | `compassio`，owner `compassio` |
| n8n 库 | `n8n`，owner `n8nuser` |
| `max_connections` | 100 |
| `shared_buffers` | 128MB |
| `wal_level` | logical |
| `archive_mode` | on |
| 存储 | 10Gi 数据 + 5Gi WAL，StorageClass `ceph-rbd-sc`（Retain） |
| 备份 | 每日 02:00，S3，保留 30 天 |
| 备份桶 | `s3://pg-backups/`，endpoint `http://10.0.0.31:7480` |
| 证书到期 | `pg16-ceph-*` 证书约 2026-12-26，CNPG 自动轮换，需监控 |
| `work_mem` | 4MB |
| `maintenance_work_mem` | 64MB |
| `effective_cache_size` | 4GB |
| `password_encryption` | scram-sha-256 |
| `ssl` | on |
| `timezone` | Etc/UTC |
| `pg_stat_statements` | 扩展可用，但**未安装/未加载** |
| `kubectl cnpg` 插件 | 已装（krew 管理，cnpg 1.30.2） |

相关 Secret（只列名字）：

| Secret | 用途 |
|---|---|
| `compassio/compassio-db-credentials` | Compassio 应用角色 `compassio` |
| `compassio/compassio-app-secrets` | 后端 `DATABASE_URL` |
| ~~`cnpg-system/pg-superuser-secret`~~ | 遗留凭据，**与 `postgres` 不匹配，勿用**（集群 `enableSuperuserAccess: false`，超管无密码） |
| `cnpg-system/pg-secret` | n8n 业务角色 |
| `cnpg-system/pg-backup-s3-creds` | S3 备份凭据 |

---

## 1. 连接数据库

### 1.1 交互式（推荐）

```bash
POD=$(kubectl -n cnpg-system get cluster pg16-ceph \
  -o jsonpath='{.status.currentPrimary}')

kubectl -n cnpg-system exec -it "$POD" -c postgres -- \
  psql -h 127.0.0.1 -U compassio -d compassio
```

解释：

- `jsonpath='{.status.currentPrimary}'`：从 Cluster CR 里**动态取当前主库 Pod 名**——主库 Pod 名不是固定的（故障切换后会变），永远别写死 `pg16-ceph-4`；
- `exec -it`：`-i` 保留标准输入、`-t` 分配 TTY，交互式 psql 必须两个都有；
- `-c postgres`：进容器的 postgres 容器（CNPG Pod 里就一个业务容器）；
- `-h 127.0.0.1`：在容器内走 TCP 连本机，触发密码认证（提示 `Password:` 时输入 `compassio` 用户密码）；
- 提示 `Password:` 时输入 `compassio` 用户密码。

### 1.2 非交互式执行单条 SQL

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

解释：

- `get secret ... | base64 -d`：K8s Secret 的值 base64 编码存着，取密码要解码；
- `-i`（不带 `-t`）：只喂标准输入，不分配 TTY，适合把 SQL/密码当参数传进去自动化执行；
- `env PGPASSWORD=...`：psql 见到环境变量就不交互问密码，整条命令无需人工输入（比把密码写在命令行参数里安全，不进 shell history 参数可见范围更小）；
- `-c`：执行单条 SQL 后退出，适合脚本里跑。

### 1.3 超级用户 / break-glass

集群 `enableSuperuserAccess: false`，`postgres` 超管**没有密码**（`pg_authid.rolpassword` 为 NULL），
`pg-superuser-secret` 里的旧凭据匹配不上，TCP 带密码连超管必然失败。

**方式一：集群内走 unix socket（实测可用，peer 认证不查密码）**

原理：psql 不带 `-h` 时走 unix socket 而非 TCP；CNPG 的 `pg_hba.conf` 对本地 socket 用 `peer` 认证——按**操作系统用户名**直接映射同名数据库角色，容器里就是 `postgres` 用户，所以不查密码也能进。

```bash
POD=$(kubectl -n cnpg-system get cluster pg16-ceph \
  -o jsonpath='{.status.currentPrimary}')

kubectl -n cnpg-system exec -it "$POD" -c postgres -- \
  psql -U postgres
```

注意这是**集群内特权通道**：只有能 `kubectl exec` 进 Pod 的人可用，反而比给超管设 TCP 密码更安全。

**方式二：需要 TCP 下的超管密码时**，把 Cluster 的 `spec.enableSuperuserAccess` 改为 `true`，
Operator 会生成标准的 `pg16-ceph-superuser` secret（真超管密码），之后按方式一同样的 TCP 命令连。

> 日常应用、巡检、导出数据不要用 `postgres`。只在创建角色/数据库、恢复、排障时使用。

### 1.4 从其他 Pod 连

```bash
kubectl -n compassio exec -i deploy/compassio-backend -- \
  psql -h pg16-ceph-rw.cnpg-system.svc \
       -U compassio -d compassio
```

解释：

- `exec -i deploy/compassio-backend`：直接进业务 Pod 跑 psql，省得再绕主库 Pod；
- `-h pg16-ceph-rw.cnpg-system.svc`：集群内 DNS 直连**读写 Service**（CNPG 维护它指向当前主库），故障切换后应用无感；
- 前提：镜像里有 `psql`。没有就用 1.1 / 1.2。

### 1.5 本地 port-forward

```bash
kubectl -n cnpg-system port-forward svc/pg16-ceph-rw 5432:5432
```

解释：`port-forward` 在本地开 5432 端口，隧道转发到集群内 `-rw` Service——适合本地工具连库调试；**仅本机可用，不适合应用长期连接**（隧道断了就断）。

然后本地：

```bash
psql "host=127.0.0.1 port=5432 dbname=compassio user=compassio"
```

解释：连接串（libpq conninfo）写法，键值对空格分隔；密码仍会交互提示，不落命令行。

### 1.6 `kubectl cnpg` 插件（已安装）

已通过 krew 安装，日常用：

```bash
kubectl krew install cnpg     # 首次安装
kubectl krew upgrade cnpg     # 升级
```

常用：

```bash
kubectl cnpg status pg16-ceph -n cnpg-system     # 集群概况（主库、实例数、条件）
kubectl cnpg psql pg16-ceph -n cnpg-system      # 进入 psql（默认连主库，可加 -R 强制）
kubectl cnpg logs cluster pg16-ceph -n cnpg-system   # 各实例日志；管道接 pretty 可美化：
kubectl cnpg logs cluster pg16-ceph -n cnpg-system | kubectl cnpg logs pretty
kubectl cnpg promote pg16-ceph pg16-ceph-3 -n cnpg-system  # 计划内切换：把指定实例提升为主
kubectl cnpg restart pg16-ceph -n cnpg-system   # 滚动重启所有实例（不触发 failover）
kubectl cnpg backup pg16-ceph -n cnpg-system    # 手动触发一次 Backup CR
kubectl cnpg report cluster pg16-ceph -n cnpg-system  # 排障报告：资源/Pod/事件/日志打包
```

> 注意：`logs` 和 `report` 是父命令，必须跟子命令（`cluster` / `operator` / `pretty`），直接跟集群名会报 usage 错误。

没装插件时，第 4 节给了原生 `kubectl` 替代命令。

---

## 2. 查看数据库、表、数据

### 2.1 psql 元命令速查

**先搞懂三个概念，再看表：**

1. **元命令（meta-command）**：psql 客户端自己的命令，以 `\` 开头，**不发给数据库服务器**，psql 收到后直接本地执行（多数是替你查系统表、格式化输出）。所以它不是 SQL，没有分号，也不出现在任何 SQL 审计日志里。SQL 关键字一律大写，元命令一律小写开头——`SELECT` 和 `\dt` 是两个世界。

2. **schema（模式）**：数据库内部的命名空间，一个库可以有很多 schema。MySQL 里没有这层（database 本身就是命名空间），所以 MySQL 老手常忽略它。**不写 schema 前缀的表名**，按 `search_path`（默认 `"$user", public`）顺序找——compassio 库里只有 `public` 一个 schema，所以 `\dt` 和 `\dt public.*` 结果一样。

3. **目录（catalog）**：`pg_catalog` 是 PG 的系统表空间（`pg_class`、`pg_attribute` 等存着所有用户对象的定义）。psql 的元命令大多是在查这些系统表并美化输出——`\dt` 底层就是查 `pg_catalog.pg_tables`。看元命令查不动的信息时，直接查系统表。

**速查表**（表后结合现网 `compassio` 库给真实示例）：

| 目的 | 命令 |
|---|---|
| 当前连接 | `\conninfo` |
| 列出数据库 | `\l` |
| 数据库 + 大小 | `\l+` |
| 切换数据库 | `\c compassio` |
| 列出 schema | `\dn` |
| schema + 属主 | `\dn+` |
| 列出表 | `\dt` |
| 表 + 大小 | `\dt+` |
| 所有 schema 的表 | `\dt *.*` |
| 指定 schema | `\dt public.*` |
| 表结构 | `\d public.users` |
| 表结构 + 存储/统计 | `\d+ public.users` |
| 索引 | `\di` / `\di+` |
| 视图 | `\dv` |
| 物化视图 | `\dm` |
| 序列 | `\ds` |
| 函数 | `\df` |
| 扩展 | `\dx` |
| 角色 | `\du` / `\du+` |
| 权限 | `\dp public.users` |
| 纵向显示 | `\x` / `\x auto` |
| 执行计时 | `\timing` |
| 关闭分页 | `\pset pager off` |
| 每 5 秒刷新 | `\watch 5` |
| 帮助 | `\?` / `\h select` |
| 退出 | `\q` |

**结合现网 `compassio` 库实测**（2026-12-09，主库 `pg16-ceph-4`）：

```text
-- \dn：库里的 schema。compassio 只有 public，属主 pg_database_owner（PG15+ 默认，属主是"数据库属主"占位角色，不是某个人）
      List of schemas
  Name  |       Owner
--------+-------------------
 public | pg_database_owner

-- \dt：public 里的 9 张业务表，全部属主 compassio
 Schema |     Name      | Type  |   Owner
--------+---------------+-------+-----------
 public | assessments   | table | compassio
 public | audit_logs    | table | compassio
 public | classes       | table | compassio
 public | llm_configs   | table | compassio
 public | notifications | table | compassio
 public | responses     | table | compassio
 public | results       | table | compassio
 public | scale_defs    | table | compassio
 public | users         | table | compassio
```

`\dn` 只显示 **1 个**（public）？但 SQL 查出来是 3 个——两个查法口径不同：

```sql
select schema_name, schema_owner from information_schema.schemata;
-- information_schema | postgres    ← 系统 schema①：SQL 标准视图
-- pg_catalog         | postgres    ← 系统 schema②：PG 系统表，元命令底层查的就是它
-- public             | pg_database_owner ← 业务 schema
```

- `pg_catalog` / `information_schema` 是**每个 PG 库自动存在**的系统 schema，不是你建的、删不掉；`\dn` 默认隐藏它们只列用户 schema，`information_schema.schemata` 如实全列——所以两边都对，只是范围不同；
- **`pg_database_owner` 是占位角色**：含义是"当前这个库的属主"——在 postgres 库里它=超管，在 compassio 库里=compassio 库属主。PG15 用它实现"public 只归属主可建表"的自动收紧；
- 注意区分两个属主：**schema 的属主**（pg_database_owner）≠ **表的属主**（compassio 角色，见上面 `\dt`）——不是一回事，别混。

`\d public.users` 的输出各段含义（**看表结构就是看这几块**）：

```text
Table "public.users"          ← 对象名，schema.表
Column | Type | Nullable | Default   ← 列定义；Default 里 nextval('users_id_seq') 说明 id 是序列自增（identity/serial 的底层）
Indexes:                       ← 索引；users_pkey 是主键，ix_users_username 是 username 唯一索引
Foreign-key constraints:       ← 外键；users.class_id → classes(id)，删 classes 前要先处理 users
Referenced by:                 ← 反向引用：哪些表的外键指向本表
```

- 想看 `n8n` 库就 `\c n8n` 切过去再 `\dt`（psql 里跨库只能重连，`\c` 是断开重连，不是 MySQL 的 `USE`）；
- **提示符 `库名=#` 左边就是当前库**：`postgres=#` 表示站在 postgres 维护库，`compassio=#` 才是业务库——`kubectl cnpg psql` 默认落 postgres 库，进去先 `select current_database();` 确认，不对就 `\c compassio` 切过去，否则 `\dn`/`\dt` 看到的是维护库的空白 public；
- 元命令查不到的（如"哪些查询在跑"），转 SQL：`pg_stat_activity` 见第 8 节附录。

### 2.2 数据库

```sql
select current_database(), current_user, version();
-- 三个自检函数：连的是哪个库、以哪个角色连的、PG 版本（排障第一步先确认"我在哪"）

select datname,
       pg_size_pretty(pg_database_size(datname)) as size
from pg_database
order by pg_database_size(datname) desc;
-- pg_database_size：库的磁盘占用字节；pg_size_pretty：转成人类可读（KB/MB/GB）。
-- pg_database 是系统表，所有库都在这行数里，含模板库（template0/1 别去动）
```

### 2.3 schema 和表

```sql
-- 用户表
select schemaname, tablename, tableowner
from pg_tables
where schemaname not in ('pg_catalog', 'information_schema')
order by schemaname, tablename;
-- pg_tables：系统视图，只列用户对象；过滤掉两个系统 schema（PG 自己的表）

-- 表大小
select relname as table,
       pg_size_pretty(pg_total_relation_size(relid)) as total_size,
       pg_size_pretty(pg_relation_size(relid)) as table_size,
       pg_size_pretty(pg_total_relation_size(relid) - pg_relation_size(relid)) as index_size
from pg_catalog.pg_statio_user_tables
order by pg_total_relation_size(relid) desc;
```

关键字逐段：

- `relname as table`：`relname`（relation name）起别名让输出列叫 table，`as` 可省；
- `pg_total_relation_size(relid)`：**总量** = 堆表 + 索引 + TOAST（超长字段的存储）；参数 `relid` 是表的内部 OID；
- `pg_relation_size(relid)`：**只有堆表本体**，不含索引；
- `总量 - 堆表` = 索引占用（PG 也有现成的 `pg_indexes_size(relid)`）；
- `pg_catalog.pg_statio_user_tables`：系统视图，**库级**只列当前库的用户表（`pg_statio` 比 `pg_stat` 多带 I/O 统计列，查大小用哪个都行）；
- `order by ... desc`：按总量降序（asc=升序）；排序列可以不在 select 列表里。

真实输出（2026-12-09 compassio 库实测）：

```text
     table     | total_size | table_size | index_size
---------------+------------+------------+------------
 users         | 272 kB     | 152 kB     | 120 kB
 responses     | 120 kB     | 32 kB      | 88 kB
 scale_defs    | 112 kB     | 8192 bytes | 104 kB   ← 索引比数据还大
 results       | 80 kB      | 16 kB      | 64 kB
 assessments   | 56 kB      | 8192 bytes | 48 kB
 notifications | 48 kB      | 8192 bytes | 40 kB
 classes       | 40 kB      | 16 kB      | 32 kB
 audit_logs    | 32 kB      | 8192 bytes | 24 kB
 llm_configs   | 16 kB      | 0 bytes    | 16 kB
```

`scale_defs` 这类"索引 > 数据"的表就是这条查询要抓的典型：索引收益低于维护成本，评估删冗余索引。

大小函数族（都吃 OID/表名，返回字节数，配 `pg_size_pretty()` 显示）：

| 函数 | 统计范围 |
|---|---|
| `pg_relation_size` | 堆表本体 |
| `pg_table_size` | 堆表 + TOAST（不含索引） |
| `pg_indexes_size` | 所有索引之和 |
| `pg_total_relation_size` | 堆 + 索引 + TOAST |
| `pg_database_size('compassio')` | 整个库 |

### 2.4 表结构、索引、约束

```sql
select column_name, data_type, is_nullable, column_default
from information_schema.columns
where table_schema = 'public' and table_name = 'users'
order by ordinal_position;
-- information_schema：SQL 标准视图；ordinal_position 按建表时的列顺序排
```

关键字逐段：

- `column_name / data_type / is_nullable / column_default`：列名、类型、可空性（YES/NO）、默认值——`column_default` 里 `nextval('users_id_seq'::regclass)` 就是序列自增的底层；
- `data_type` 两个细节：`role` 列显示 `USER-DEFINED`（自定义类型，如 userrole 枚举）；`username` 显示 `character varying` **不带长度**——information_schema 把类型和修饰符拆开，长度在另一列 `character_maximum_length` 里（`\d` 显示的 `character varying(64)` 是拼好的）；
- `information_schema`：SQL 标准视图（MySQL/SQL Server 同名），跨库通用；PG 私有的 `pg_catalog` 信息更全更快——**人肉看结构用 `\d`，写脚本/迁移比对用这条**；
- `where table_schema='public' and table_name='users'`：字符串比较**大小写敏感**，`'Users'` 查不到；
- `order by ordinal_position`：按建表列顺序，不写则顺序不保证。

真实输出（2026-12-09 实测，13 列）：

```text
     column_name      |          data_type          | is_nullable |          column_default
----------------------+-----------------------------+-------------+-----------------------------------
 id                   | integer                     | NO          | nextval('users_id_seq'::regclass)
 role                 | USER-DEFINED                | NO          |
 username             | character varying           | NO          |
 password_hash        | character varying           | NO          |
 must_change_password | boolean                     | NO          |
 real_name            | character varying           | NO          |
 gender               | character varying           | NO          |
 phone                | character varying           | YES         |
 class_id            | integer                     | YES         |
 is_active            | boolean                     | NO          |
 created_at           | timestamp without time zone | NO          |
 is_homeroom          | boolean                     | NO          | false
 initial_password     | character varying           | YES         |
```

这个视图还能这么用：

```sql
-- 全字段版（要类型长度就用这个）
select column_name, data_type, character_maximum_length,
       is_nullable, column_default
from information_schema.columns
where table_schema = 'public' and table_name = 'users'
order by ordinal_position;

-- 全库找哪些表有 created_at 列（迁移/审计常用）
select table_name from information_schema.columns
where table_schema = 'public' and column_name = 'created_at';

-- 所有用户表清单（information_schema 版的 pg_tables）
select table_name from information_schema.tables
where table_schema = 'public' and table_type = 'BASE TABLE';
```

```sql
select indexname, indexdef
from pg_indexes
where schemaname = 'public' and tablename = 'users';
-- 索引名 + 重建索引的完整 DDL。pg_indexes 是库级视图：连 compassio 才看得到这 2 个，
-- 连 postgres 库跑同一条返回 0 行（又一例"先站对库"）

select conname, contype, pg_get_constraintdef(oid) as definition
from pg_constraint
where conrelid = 'public.users'::regclass;
-- contype 代码：p=主键 u=唯一 f=外键 c=检查约束；
-- 'public.users'::regclass：文本表名转成 OID，PG 内部按 OID 认对象
```

真实输出（2026-12-09 实测）：

```text
     indexname     |                                   indexdef
-------------------+------------------------------------------------------------------------------
 users_pkey        | CREATE UNIQUE INDEX users_pkey ON public.users USING btree (id)
 ix_users_username | CREATE UNIQUE INDEX ix_users_username ON public.users USING btree (username)
```

`indexdef` 逐段拆（`CREATE UNIQUE INDEX users_pkey ON public.users USING btree (id)`）：

- `CREATE UNIQUE INDEX`：建法——**唯一索引**（支撑主键/唯一约束；纯查询加速索引写 `CREATE INDEX` 不带 UNIQUE）；
- `users_pkey`：索引名。主键自动命名 `表名_pkey`；`ix_` 前缀是 SQLAlchemy 命名约定，对应 models.py 里 `unique=True, index=True` 的列声明；
- `ON public.users`：挂在哪个表；
- `USING btree`：**访问方法**——btree=平衡树（默认，擅长 `=`/范围/`LIKE 'x%'`）；其他方法看场景：GIN（jsonb/数组/全文）、BRIN（海量追加大表）、GiST（几何/最近邻）；
- `(id)`：索引列；复合索引 `(a, b)` **列顺序有意义**（最左前缀：只有带 a 的查询能吃到）。

实用点：

- indexdef **可直接当 DDL 用**（重建、迁移比对、文档留档）；注意它是按 catalog 重建的文本，个别存储参数可能省略；
- 看 `USING` 就能判断索引类型——本库 15 个索引全是 btree，jsonb 列（llm_configs.extra_headers）没有 GIN 索引，JSON 查询只能顺序过滤；
- indexdef 只证明"索引存在"，不证明"查询用上"——验证还得 EXPLAIN（实测 `where id=1` → Index Scan using users_pkey）。

### 2.5 查数据

```sql
select * from public.users limit 20;

select * from public.users order by id desc limit 20;

select id, username, created_at
from public.users
where created_at >= now() - interval '7 days'
order by created_at desc
limit 50;

select count(*) from public.users;

-- 按试卷统计作答数（responses 实际列：id/assessment_id/item_id/value/answered_at，没有 status）
select assessment_id, count(*)
from public.responses
group by assessment_id
order by count(*) desc;

-- 按天统计作答量（date_trunc 把时间戳截断到天）
select date_trunc('day', answered_at) as day, count(*)
from public.responses
group by 1
order by 1 desc;
```

> 生产大表不要直接 `select *` 或频繁 `count(*)`。先 `limit`，需要精确值时再全表统计。

补充：`now() - interval '7 days'` 是 PG 的 interval 算术（MySQL 是 `DATE_SUB(now(), INTERVAL 7 DAY)`）；`group by` 聚合前先想好分组维度（这张表按 `assessment_id` 或按天分组才有业务意义）。

### 2.6 估算行数

```sql
select relname, n_live_tup, n_dead_tup, last_autovacuum
from pg_stat_user_tables
order by n_live_tup desc;
```

`n_live_tup` 是统计估算值。大表排查优先用它，避免 `count(*)` 扫全表。

### 2.7 导出 CSV

```bash
POD=$(kubectl -n cnpg-system get cluster pg16-ceph \
  -o jsonpath='{.status.currentPrimary}')
PASS=$(kubectl -n compassio get secret compassio-db-credentials \
  -o jsonpath='{.data.password}' | base64 -d)

kubectl -n cnpg-system exec -i "$POD" -c postgres -- \
  env PGPASSWORD="$PASS" psql \
  -h 127.0.0.1 -U compassio -d compassio \
  -c "COPY (select * from public.users order by id) TO STDOUT WITH CSV HEADER" \
  > /tmp/users.csv
```

解释：

- `COPY (...) TO STDOUT`：**服务器端** COPY，PG 进程直接吐 CSV 到管道，psql 透传，`>` 重定向落本地文件——比客户端 `\copy` 快，且不受客户端内存限制；
- `WITH CSV HEADER`：CSV 格式 + 首行列名；
- 模式同 1.2（secret 取密码 + exec -i），只把 `-c` 的 SQL 换成 COPY；
- 导大表建议加分批条件（按 id 范围），避免一次性撑爆本地磁盘和 Pod 输出缓冲。

### 2.8 各表职责与重要查询

**表关系**（谁引用谁）：

```text
users ──┬──< assessments ──< responses        学生发起测评 → 逐题作答
        │         │
        │         └──── results               每份测评一条汇总
        ├──< classes ── head_teacher_id → users  班级 + 班主任
        ├──< audit_logs（actor_id）             操作留痕
        └──< notifications（ref_student_id）     通知
scale_defs：量表定义（题目/选项 JSON），assessments 按 scale_id 引用
llm_configs：LLM 接入配置，与业务表无外键
```

**各表职责与重要查询**（2026-12-09 实测列名）：

**users——用户（管理员/教师/学生三合一）**

```sql
-- 按角色统计用户数
select role, count(*) from public.users group by role;
-- 停用账号清单（is_active=false 的要人工跟进）
select id, username, real_name, role, is_active
from public.users where not is_active;
```

关键列：`role`（枚举，库内存大写 SCHOOL_ADMIN/TEACHER/STUDENT）、`class_id`（学生所在班 / 教师所带班）、`is_homeroom`（是否班主任）。

**classes——班级**

```sql
-- 各年级班级数
select grade_level, count(*) from public.classes group by grade_level;
```

关键列：`name`（唯一）、`grade_level`（枚举 g4/junior/senior/college）、`head_teacher_id`（班主任 → users）。

**scale_defs——量表定义**

```sql
-- 已加载的量表清单（scale_id 唯一）
select scale_id, version, loaded_at from public.scale_defs order by loaded_at desc;
```

关键列：`scale_id`（如 SCL-90、PHQ-9 等量表代码）、`payload`（jsonb：整份量表的题目+选项定义，游戏的"题库"）。

**assessments——测评实例（一次测评一行）**

```sql
-- 测评完成率
select status, count(*) from public.assessments group by status;
-- 在测中的测评（超时未交的排查入口）
-- 注意：status 是枚举列，DB 里存的是大写 IN_PROGRESS（SQLAlchemy 用枚举成员名
-- 建枚举，不是代码里的小写值）——raw SQL 必须写大写，写 'in_progress' 报
-- invalid input value for enum
select id, user_id, scale_id, started_at
from public.assessments
where status = 'IN_PROGRESS'
  and started_at < now() - interval '24 hours';
```

关键列：`user_id`（谁做的）、`scale_id`（哪套量表）、`status`（枚举大写 IN_PROGRESS/COMPLETED）、`item_order`（jsonb：答题顺序，JsonListType 追踪原地变更）。

**responses——作答明细（一行一题）**

```sql
-- 按试卷统计作答数
select assessment_id, count(*) from public.responses group by assessment_id order by 2 desc;
-- 按天统计作答量
select date_trunc('day', answered_at) as day, count(*)
from public.responses group by 1 order by 1 desc;
-- 答题进度（已答题数 / 量表总题数）
select a.id, count(r.id) as answered
from public.assessments a
left join public.responses r on r.assessment_id = a.id
group by a.id order by answered desc;
```

关键列：`assessment_id`、`item_id`、`value`（选项值）、`answered_at`；(assessment_id, item_id) 唯一——答同一题只留最新值（upsert）。

**results——测评汇总（每份测评一条）**

```sql
-- 各量表的风险检出统计（risk_flags 是 jsonb 数组）
select a.scale_id, count(*) as total,
       count(*) filter (where r.risk_flags is not null and r.risk_flags != '[]'::jsonb) as flagged
from public.assessments a
join public.results r on r.assessment_id = a.id
group by a.scale_id;
```

关键列：`scores`（jsonb 各项得分）、`risk_flags`（jsonb 风险标记数组）、`llm_summary`（LLM 生成的文字总结）、`fallback_used`（LLM 失败走兜底）。

**notifications——通知**

```sql
-- 未读通知积压（severity 枚举大写 INFO/HIGH/CRITICAL）
select severity, count(*) from public.notifications
where not "read" group by severity;
```

关键列：`recipient_role`（枚举大写 SCHOOL_ADMIN/TEACHER/STUDENT）、`severity`（枚举大写 INFO/HIGH/CRITICAL）、`title`/`body`、`ref_student_id`、`read`（布尔列名是保留字，**必须加双引号**）；(recipient_role, ref_student_id, title, body) 唯一——同内容同对象只留一条（原子去重，配合 INSERT ... ON CONFLICT）。

**audit_logs——审计日志**

```sql
-- 最近操作流
select created_at, actor_id, action, detail
from public.audit_logs order by created_at desc limit 50;
```

关键列：`actor_id`、`action`（操作码）、`detail`（jsonb 上下文）。

**llm_configs——LLM 接入配置**

```sql
-- 当前生效的 LLM 配置（is_active / is_default）
select name, provider_key, model, is_active, is_default
from public.llm_configs where is_active;
```

关键列：`provider_key`、`base_url`、`api_key`（**敏感**）、`model`、`extra_headers`（jsonb）、`is_default`。

> 查询习惯：jsonb 列过滤用 `->>`（取文本）：`where risk_flags @> '["sleep"]'`（`@>` 含 jsonb 数组元素）、`where extra_headers->>'x-api-key' = ...`。大表 `audit_logs`/`responses` 增长快，定期归档。

### 3.1 CNPG 架构

```text
cnpg-controller-manager (Operator)
  └── Cluster pg16-ceph
        ├── pg16-ceph-4 (primary, worker02)
        ├── pg16-ceph-3 (replica, worker01)
        ├── Service pg16-ceph-rw  → primary
        ├── Service pg16-ceph-r   → any instance
        ├── Service pg16-ceph-ro  → replica
        └── Backup / ScheduledBackup → S3
```

要点：

- Operator 负责创建 Pod、Service、PVC、证书、备份、故障切换；
- 主库 Pod 不是固定名字，**永远用 `.status.currentPrimary`**；
- 应用只连 `-rw`，不要连 Pod IP；
- 备库可能落后，`-ro` 不适合“写后立刻读”；
- `maxSyncReplicas=0` 是异步复制，故障切换可能丢最近事务（RPO > 0）；
- 计划内切换优先用 `kubectl cnpg promote`，不要直接删主库 Pod；
- 不要手改 `postgresql.conf`，参数走 `spec.postgresql.parameters`。

### 3.2 连接与池化

**概念：PG 的一个连接 = 一个后端进程**

MySQL 的连接是线程，PG 的连接是**进程**——每来一个连接，postmaster 就 fork 一个独立后端进程，各自带一份内存开销（每后端固定几 MB 量级，查询内存再叠加）。所以：

- `max_connections=100` 的含义不是"能扛 100 个并发查询"，而是"最多 100 个后端进程"——内存随连接数线性涨，100 连接就是 GB 级固定开销；
- 应用侧连接池（SQLAlchemy pool 等）每个副本保持 N 条**长连接**：**副本数 × 池大小 = 总连接数**。Compassio 现网约 9 个、n8n 约 1 个，就是多副本池化后的常态；
- 连接不够用时**先池化后端**（PgBouncer，或 CNPG `Pooler` CR——把成百上千客户端连接复用到几十个服务端连接），而不是调大 `max_connections`：调大只是放大内存账单，问题没解决。

现网事实：

- `max_connections=100`，当前 Compassio 约 9 个连接，n8n 约 1 个；
- 应用连接池 + 多副本时，连接数会线性增长；
- 监控 `pg_stat_activity`，重点看：
  - `state='idle in transaction'`
  - `wait_event_type='Lock'`
  - `query_start` 很久以前
- 终止会话：

```sql
select pg_cancel_backend(pid);      -- 温和，取消当前查询
select pg_terminate_backend(pid);   -- 强制断开，慎用
```

解释（`pg_stat_activity` 常用列）：

- `state`：`active`（正在执行）/ `idle`（空闲等语句）/ **`idle in transaction`**（开了事务没提交，卡住 vacuum 和 DDL 的头号元凶）/ `fastpath function call` 等；
- `wait_event_type`：`Lock`（等锁）、`IO`（等磁盘）、`Client`（等客户端收发）等，空闲连接是 NULL；
- `query_start` 很久以前 = 长事务，长事务会阻止 VACUUM 清理和事务 ID 冻结；
- `pg_cancel_backend(pid)`：给目标后端进程发 cancel 请求，查询中止、连接还在；`pg_terminate_backend(pid)`：直接杀掉连接，慎用；`pid` 就是 `pg_stat_activity.pid`（PG 的后端进程号，不是 MySQL 的连接 ID 概念但作用一样）。

不要终止 `postgres`、`streaming_replica`、备份进程。

### 3.3 MVCC、VACUUM、autovacuum

**概念：MVCC（多版本并发控制）——PG 读写互不阻塞的原理**

PG 的 `UPDATE` **不原地改行**：旧版本标记死亡、新版本另写一行；`DELETE` 只是把行标记死亡。判断一行对某个事务可不可见，靠行头的两个事务号：

- `xmin`：插入该行的事务号（谁生的）；
- `xmax`：删除/更新该行的事务号（谁杀的；未提交不算数）。

事务开工时拍一张"快照"，之后只看得见 **xmin 已提交且 xmax 未提交** 的行。所以：

- 读者永远看到一致的旧版本，不会被写阻塞；
- 写者不用等读者放锁——代价是**旧版本（死元组 dead tuples）留在表里占空间**，必须有人打扫，这就是 VACUUM 的存在意义。

对比 MySQL InnoDB：当前版本 + undo log 回滚、purge 线程后台清理；PG 是"版本全在表里"，清理靠 VACUUM。

**概念：VACUUM / autovacuum —— 打扫死元组**

死元组的空间被标记"可复用"（新行可以填进来），但**文件不缩小、空间不还给 OS**——`VACUUM` 只标记复用，`VACUUM FULL` 才会物理重写缩文件（拿排他锁，生产慎用）。autovacuum 是**守护进程**（不是定时任务），某表死元组跨过阈值就触发：

```
触发条件 ≈ autovacuum_vacuum_threshold + autovacuum_vacuum_scale_factor × 估算行数
（默认 50 + 20%——即死元组占比跨过阈值才触发，不是每隔 N 分钟跑一遍）
```

autovacuum 顺带做两件事：标记空间可复用 + 刷新统计信息（相当于顺手 ANALYZE）。另外它还负责"冻结"（FREEZE）：把老版本的 xmin/xmax 抹成 FrozenXID，让老版本不再依赖任何事务——**事务号是 32 位（约 21 亿）会回卷**，这就是 `age(datfrozenxid)` 必须监控的原因。

必须会看：

```sql
select relname, n_live_tup, n_dead_tup,
       last_vacuum, last_autovacuum, last_analyze, last_autoanalyze
from pg_stat_user_tables
order by n_dead_tup desc;
```

维护命令：

```sql
analyze public.users;
vacuum (verbose, analyze) public.users;
```

解释：

- `ANALYZE`：只采样表刷新统计信息（给查询规划器用），不动数据；`VACUUM`：标记死元组空间可复用，顺带更新可见性地图；
- 死元组堆积快的大表可单独调参：`alter table public.users set (autovacuum_vacuum_scale_factor = 0.05);`（5% 就触发）。

注意：

- `VACUUM` 不锁表，可在线执行；
- `VACUUM FULL` 会排他锁，生产慎用；
- `VACUUM` 不能在事务块里执行；
- 长事务会阻止 vacuum，监控 `pg_stat_activity.xact_start`；
- 事务 ID 回卷风险看：

```sql
select datname, age(datfrozenxid) as xid_age
from pg_database
order by xid_age desc;
```

当前 `compassio`、`n8n` 的 `xid_age` 约 1 万，健康。

### 3.4 备份与恢复

现网：

- 每日 `02:00` 全量备份到 S3，保留 30 天；
- `ScheduledBackup/pg16-ceph-daily-full`；
- 备份状态看 `Backup` CR 和 Cluster condition `LastBackupSucceeded`；
- S3 endpoint `http://10.0.0.31:7480`，bucket `pg-backups`。

查看：

```bash
kubectl -n cnpg-system get scheduledbackup   # 定时备份策略 CR（谁、按什么计划跑）
kubectl -n cnpg-system get backup            # 每次实际备份的 CR（phase: completed/failed）
kubectl -n cnpg-system describe backup <name>  # 单个备份详情：起止时间、失败原因、WAL 归档段
kubectl -n cnpg-system get cluster pg16-ceph \
  -o jsonpath='{.status.conditions}{"\n"}'   # Cluster 状态条件：LastBackupSucceeded 等健康信号
```

手动备份（原生 CR）：

```bash
cat <<EOF | kubectl apply -f -
apiVersion: postgresql.cnpg.io/v1
kind: Backup
metadata:
  name: pg16-ceph-manual-$(date +%Y%m%d%H%M)
  namespace: cnpg-system
spec:
  cluster:
    name: pg16-ceph
EOF
```

解释：

- `cat <<EOF | kubectl apply -f -`：heredoc 把 YAML 从 stdin 喂给 `kubectl apply`——`-` 表示读标准输入，不用落临时文件；
- `kind: Backup`：声明一次**物理备份**（CNPG 走 barman，含 WAL，可 PITR）；`name` 带时间戳防重名冲突；
- 和下面 `pg_dump` 的**逻辑备份**是两条路：物理=整实例字节级（恢复快、可回滚到任意时间点），逻辑=单库对象级（跨版本迁移、只导某库）。

逻辑备份（单库，最常用）：

```bash
POD=$(kubectl -n cnpg-system get cluster pg16-ceph \
  -o jsonpath='{.status.currentPrimary}')

kubectl -n cnpg-system exec "$POD" -c postgres -- \
  pg_dump -U postgres -d compassio -Fc \
  > /root/backup/compassio-$(date +%Y%m%d-%H%M%S).dump
```

解释：

- `pg_dump -Fc`：自定义压缩格式，体积小、还原快，但**只能用 `pg_restore` 还原**（plain SQL 文本用 `pg_dump | psql` 还原）；
- `-U postgres`：不带 `-h` 走 unix socket，peer 认证免密（同 1.3 方式一）；
- `exec` 不带 `-i`：pg_dump 只写 stdout，不需要喂 stdin。

恢复原则：

- **不要在共享生产集群上直接覆盖恢复**；
- 逻辑恢复先建临时库，验证行数和应用，再切换；
- CNPG 物理恢复/PITR 必须新建 Cluster，通过 `bootstrap.recovery` + `externalClusters` 指向 S3；
- 恢复前确认原 Cluster 的 `serverName`、S3 凭据、WAL 归档完整；
- 恢复演练至少每季度一次。

### 3.5 复制、高可用、切换

查看复制：

```sql
-- 主库上执行：每个备库的复制状态
select client_addr, state, sync_state,
       sent_lsn, replay_lsn,
       pg_wal_lsn_diff(sent_lsn, replay_lsn) as lag_bytes
from pg_stat_replication;

-- 备库上执行：接收端视角
select status, sender_host, sender_port,
       received_lsn, latest_end_lsn, last_msg_send_time
from pg_stat_wal_receiver;
```

解释：

- `sent_lsn`：主库**已发送**的 WAL 位置；`replay_lsn`：备库**已回放**的位置；两者差 = 积压字节数（`lag_bytes`），0 = 追平；
- `sync_state`：`async`（异步，可能丢）/ `sync`（同步，RPO=0）/ `quorum`（多数派确认）；
- `pg_stat_wal_receiver` 是备库上的对偶视图：确认"接收端活着"用 `status=streaming`；
- 延迟大先看 `last_msg_send_time` 是否很久没更新——很久没更新是**网络断流**，不是积压。

当前：

```text
10.244.5.72 | streaming | async | lag 0
```

注意：

- `sync_state=async`：故障切换可能丢数据；
- 如果业务要求 RPO=0，需要配置同步复制（`minSyncReplicas`/`maxSyncReplicas`），会牺牲写入延迟；
- 备库延迟大时，不要直接切主；
- 计划内切换用 `kubectl cnpg promote`；
- 直接删除主库 Pod 会触发 failover，但不可控，业务会短暂报错；
- 切换后应用连接池可能持有坏连接，必要时 `rollout restart` backend。

### 3.6 监控指标

必须监控：

| 类别 | 查询/指标 |
|---|---|
| 连接数 | `pg_stat_activity`、`pg_stat_database.numbackends` |
| 长事务 | `now()-xact_start` |
| 锁等待 | `pg_locks.granted=false`、`pg_blocking_pids` |
| 复制延迟 | `pg_stat_replication`、`pg_wal_lsn_diff` |
| WAL 归档 | `pg_stat_archiver.failed_count` |
| 备份 | Cluster `LastBackupSucceeded`、`Backup.phase` |
| 死元组 | `pg_stat_user_tables.n_dead_tup` |
| 事务 ID | `age(datfrozenxid)` |
| 缓存命中 | `blks_hit/(blks_hit+blks_read)` |
| 磁盘 | PVC 使用率、WAL 目录 |
| 证书 | `status.certificates.expirations` |
| 慢查询 | `log_min_duration_statement` / `pg_stat_statements` |

当前 Compassio 缓存命中率约 99.99%，n8n 约 99.97%。

> CNPG 的 `enablePodMonitor: false`，目前没有自动抓取 PG 指标。需要时再开，避免影响现有监控。

### 3.7 性能与 SQL 技巧

```sql
-- 只看计划（估算，不执行）
explain select * from public.users where id = 1;

-- 实际执行 + 缓存统计
explain (analyze, buffers)
select * from public.users where id = 1;
```

解释：

- `EXPLAIN` 只有估算计划；`(analyze, ...)` 会**真实执行**并统计实际行数/耗时——写操作（INSERT/UPDATE/DELETE）禁用，会改数据；
- `buffers`：每个计划节点的缓存命中/读盘次数——`Shared Read` 高说明没吃到 `shared_buffers`，先怀疑索引没走对；
- 结果看 `Seq Scan`（全表扫）出现在不该出现的地方、估算行数 vs 实际行数差一个数量级以上（统计信息过期）→ 先 `ANALYZE`。

注意：

- 大表建索引用：

```sql
create index concurrently idx_users_created_at
on public.users (created_at);
```

- `CREATE INDEX CONCURRENTLY` 不能在事务块里执行；
- 失败会留下 `INVALID` 索引，需要 `DROP INDEX CONCURRENTLY` 后重建；
- 重建索引用 `REINDEX CONCURRENTLY`（PG12+）；
- 查看进度：

```sql
select * from pg_stat_progress_create_index;
select * from pg_stat_progress_vacuum;
```

- `work_mem` 是每个排序/哈希操作的内存，不是每连接；
- 不要全局把 `work_mem` 调很大，容易 OOM；会话级设置：

```sql
set local work_mem = '64MB';
```

- 慢查询日志可通过 CNPG 参数开启（会影响日志量）：

```yaml
spec:
  postgresql:
    parameters:
      log_min_duration_statement: "1s"
```

- `pg_stat_statements` 当前未加载。要启用需要：

```yaml
spec:
  postgresql:
    parameters:
      shared_preload_libraries: "pg_stat_statements"
```

然后重启集群（影响 n8n），再在目标库：

```sql
create extension if not exists pg_stat_statements;
```

> 共享集群上开启/重启要先和 n8n 业务确认。

### 3.8 变更与 DDL

- PostgreSQL 的 DDL 是事务性的，可以回滚，但**锁仍然真实存在**；
- 变更前设置锁超时，避免把业务堵死：

```sql
begin;
set local lock_timeout = '3s';   -- 事务内生效：3 秒拿不到表锁就中止并报错，而不是无限排队堵死业务
alter table public.users add column nickname text;
commit;
```

解释：

- `set local lock_timeout`：事务级设置，commit 后自动还原；DDL 要拿 `AccessExclusiveLock`（最重），业务长查询持锁时 DDL 会排队，排队又反过来堵住新查询——雪崩式阻塞，`lock_timeout` 是止损阀；
- PG11+ 加带默认值的列**只改 catalog**，缺省值读时计算，不重写表（MySQL 5.7 之前会全表重写）——所以这条在 compassio 的大表上也是秒级；
- 但改列类型、加 NOT NULL 约束仍然要重写/全表扫，先 `EXPLAIN` 评估再执行。

- `ALTER TABLE ... ADD COLUMN ... DEFAULT` 在 PG11+ 很快，不会全表重写；
- 修改列类型、加约束可能重写/扫表，先评估；
- 大表加索引用 `CONCURRENTLY`；
- 发布前先备份，发布后用 `EXPLAIN`/行数/接口验证；
- 不要在业务高峰做 `VACUUM FULL`、`CLUSTER`、大表 `REINDEX`。

### 3.9 安全

- 应用只用 `compassio` 角色，**不要给 SUPERUSER/CREATEDB/CREATEROLE**；
- `postgres` 只用于 break-glass；
- `password_encryption=scram-sha-256`；
- `ssl=on`，CNPG 自动管理证书；
- 不要手改 `pg_hba.conf`，由 Operator 管理；
- 不要把密码写进 Git、命令行、Issue、CI 日志；
- 最小权限：按 schema/table 授权，不要 `GRANT ALL ON DATABASE` 给所有人；
- `public` schema 的默认权限在 PG15+ 有变化，定期检查：

```sql
\dn+   -- schema 列表 + 属主 + ACL（谁有什么权限）；确认 public 的属主和授权现状
select has_schema_privilege('compassio', 'public', 'CREATE');
-- 逐权限检查：当前角色能否对 public schema 做 CREATE（建表/建函数）。
-- PG15+ 默认收紧：public 不再自动给 PUBLIC 角色 CREATE——
-- compassio 若没被显式授权，这里返回 false，新应用角色在这建表会报 permission denied
```

- 需要审计时再评估 `pgaudit`，当前未安装。

### 3.10 Kubernetes / CNPG 运维技巧

```bash
# 集群状态
kubectl -n cnpg-system get cluster pg16-ceph          # CR 概况：实例数、conditions、当前主库
kubectl -n cnpg-system describe cluster pg16-ceph      # 事件、警告、最后配置变更——排障第一站

# Pod 和角色
kubectl -n cnpg-system get pods -l cnpg.io/cluster=pg16-ceph \
  -o custom-columns='POD:.metadata.name,ROLE:.metadata.labels.cnpg\.io/instanceRole,NODE:.spec.nodeName,READY:.status.containerStatuses[0].ready'
# -l 按标签筛 Pod（cnpg.io/cluster 是 CNPG 打的集群标签）；
# custom-columns 自定义输出列：instanceRole 标签区分 primary/replica，nodeName 看主库落哪个节点

# Service 指向
kubectl -n cnpg-system get endpoints pg16-ceph-rw
# Endpoints = Service 实际后端地址列表；-rw 的 endpoints 应该只有主库 Pod IP，
# 空了或指向旧主 = 切换异常，应用会连不上

# 日志
kubectl -n cnpg-system logs pg16-ceph-4 -c postgres             # 指定实例的 PG 日志（写死实例名仅用于已知主库时）
kubectl -n cnpg-system logs deploy/cnpg-controller-manager     # Operator 日志：CR 变更、切换决策在这看

# 事件
kubectl -n cnpg-system get events --sort-by=.lastTimestamp
# --sort-by 按时间戳排序；事件是 K8s 层时间线（调度、挂卷、探针失败），和 PG 日志互补

# 备份
kubectl -n cnpg-system get backup,scheduledbackup
kubectl -n cnpg-system describe backup <name>

# 证书到期
kubectl -n cnpg-system get cluster pg16-ceph \
  -o jsonpath='{.status.certificates.expirations}{"\n"}'
# jsonpath 抠 CR 里 Operator 维护的证书到期时间；CNPG 会自动轮换，但轮换卡住时先看这里
```

常见操作：

- **扩容副本**：

```bash
kubectl -n cnpg-system patch cluster pg16-ceph --type merge \
  -p '{"spec":{"instances":3}}'
```

- **扩存储**（只能扩不能缩）：

```bash
kubectl -n cnpg-system patch cluster pg16-ceph --type merge \
  -p '{"spec":{"storage":{"size":"20Gi"}}}'
```

- **改参数**：

```bash
kubectl -n cnpg-system patch cluster pg16-ceph --type merge \
  -p '{"spec":{"postgresql":{"parameters":{"log_min_duration_statement":"1s"}}}}'
```

部分参数需要重启；`primaryUpdateStrategy: unsupervised` 时 Operator 可能自动重启主库，务必在维护窗口做。

三条 patch 的通用解释：

- `--type merge`：JSON merge patch——**只改给出的字段，其余原样保留**（区别于 strategic/JSON patch 的整体替换语义），所以改 `instances` 不会动 storage 和 parameters；
- `-p '<json>'`：补丁内容直接当字符串传，JSON 里注意引号转义；
- 改完 `get cluster -o yaml` 确认 `spec` 生效；Operator  reconcile 有延迟（秒级），改完不是立刻变；
- 扩存储后 PG 需要重启实例才能认到新空间（CNPG 会处理）；**只能扩不能缩**，缩容要重建集群。

- **重启**：优先用 `kubectl cnpg restart`；没插件时删除备库 Pod 安全，删除主库会触发 failover。
- **节点维护**：drain 前确认主库在哪个节点，尽量先 promote 到另一节点；否则直接 drain 会触发 failover。
- **PVC**：StorageClass 是 `Retain`，删除 Cluster/PVC 后可能留下 Released PV 和 Ceph RBD 镜像，需要人工清理。
- **Operator 升级**：当前 `1.22.0`，升级前看 release notes，先备份，再升级 Operator。

---

## 4. 常用运维命令速查

```bash
# 当前主库（jsonpath 动态取，原理见 1.1——主库 Pod 名不固定，永远别写死）
POD=$(kubectl -n cnpg-system get cluster pg16-ceph \
  -o jsonpath='{.status.currentPrimary}')

# 集群概况（-o wide 多列节点、就绪状态）
kubectl -n cnpg-system get cluster pg16-ceph -o wide
kubectl -n cnpg-system get pods -l cnpg.io/cluster=pg16-ceph -o wide

# 备份（CR 列表，见 3.4 解释）
kubectl -n cnpg-system get scheduledbackup,backup

# 事件（按时间排序后只看最近 30 条）
kubectl -n cnpg-system get events --sort-by=.lastTimestamp | tail -30

# 进入 psql（同 1.1：exec -it + 容器内 TCP 连本机）
kubectl -n cnpg-system exec -it "$POD" -c postgres -- \
  psql -h 127.0.0.1 -U compassio -d compassio

# 逻辑备份（-Fc 自定义格式，只能 pg_restore 还原；-U postgres 走 socket 免密，见 3.4）
kubectl -n cnpg-system exec "$POD" -c postgres -- \
  pg_dump -U postgres -d compassio -Fc > /root/backup/compassio.dump

# 逻辑恢复（先建空库！）
kubectl -n cnpg-system exec -i "$POD" -c postgres -- \
  pg_restore -U postgres -d compassio_restore < /root/backup/compassio.dump
```

解释：

- `pg_restore -d compassio_restore`：`-d` 指向**已存在的空库**——pg_restore 不会自己建库，目标库要先 `create database compassio_restore`（这步在 psql 里做）；
- `<` 从本地文件喂进 exec 的 stdin（`-i` 保留输入），和 1.2 的 `env PGPASSWORD` 模式同理，只是数据方向相反；
- 恢复目标建议用独立临时库验证行数/应用，再切换——**不要直接覆盖生产库**（见 3.4 恢复原则）。

---

## 5. PostgreSQL 与 MySQL 的区别

### 5.1 概念差异

| 维度 | PostgreSQL | MySQL |
|---|---|---|
| 实例/库 | 一个实例可有多个数据库，库之间不能直接跨库查询 | 一个实例可有多个数据库，支持 `db.table` 跨库 |
| schema | 数据库内的 schema，默认 `public` | database 近似 schema，一般没有独立 schema 层 |
| 用户 | 角色是集群级，`GRANT` 到库/schema/表 | 用户是 `user@host`，权限到库/表 |
| 标识符 | 不加引号折叠为小写，引用用 `"` | 反引号 `` ` ``，大小写受 `lower_case_table_names` 影响 |
| 默认隔离级别 | READ COMMITTED | InnoDB 默认 REPEATABLE READ |
| DDL 事务 | 可回滚 | 多数 DDL 隐式提交 |
| MVCC 清理 | 必须 VACUUM/autovacuum | InnoDB undo log/purge |
| 复制 | WAL streaming / logical decoding | binlog（ROW/STATEMENT） |
| 备份 | `pg_dump` / `pg_basebackup` / CNPG barman | `mysqldump` / XtraBackup / binlog |
| 高可用 | CNPG / Patroni / repmgr | InnoDB Cluster / MHA / Orchestrator |

> 角色、权限体系、schema、MVCC/WAL、扩展等核心概念的展开讲解见 **5.6**。

### 5.2 常用命令对照

| 目的 | PostgreSQL | MySQL |
|---|---|---|
| 列出库 | `\l` | `SHOW DATABASES;` |
| 切换库 | `\c db` | `USE db;` |
| 列出表 | `\dt` | `SHOW TABLES;` |
| 表结构 | `\d table` | `DESCRIBE table;` |
| 建表语句 | `pg_dump --schema-only -t table` | `SHOW CREATE TABLE table;` |
| 索引 | `\di` / `pg_indexes` | `SHOW INDEX FROM table;` |
| 权限 | `\dp` | `SHOW GRANTS FOR user;` |
| 用户 | `\du` | `SELECT user, host FROM mysql.user;` |
| 进程 | `pg_stat_activity` | `SHOW PROCESSLIST;` |
| 杀查询 | `pg_cancel_backend(pid)` | `KILL QUERY id;` |
| 杀连接 | `pg_terminate_backend(pid)` | `KILL id;` |
| 变量 | `SHOW name;` / `pg_settings` | `SHOW VARIABLES LIKE ...;` |
| 锁 | `pg_locks` / `pg_blocking_pids` | `performance_schema.data_locks` / `SHOW ENGINE INNODB STATUS` |
| 执行计划 | `EXPLAIN (ANALYZE, BUFFERS)` | `EXPLAIN ANALYZE` |
| 慢查询 | `pg_stat_statements` / `log_min_duration_statement` | slow query log / `performance_schema` |
| 纵向显示 | `\x` | `\G` |
| 客户端 | `psql` | `mysql` |

### 5.3 SQL 语法差异

| 场景 | PostgreSQL | MySQL |
|---|---|---|
| 自增 | `generated by default as identity` / `serial` | `AUTO_INCREMENT` |
| 取刚插入 ID | `INSERT ... RETURNING id` | `LAST_INSERT_ID()` |
| Upsert | `INSERT ... ON CONFLICT (...) DO UPDATE` | `INSERT ... ON DUPLICATE KEY UPDATE` |
| 忽略冲突 | `ON CONFLICT DO NOTHING` | `INSERT IGNORE` |
| 分页 | `LIMIT 10 OFFSET 20` | `LIMIT 20, 10` |
| 字符串拼接 | `a || b` | `CONCAT(a, b)` |
| 分组拼接 | `string_agg(col, ',')` | `GROUP_CONCAT(col)` |
| 空值替换 | `COALESCE(a, b)` | `IFNULL(a, b)` / `COALESCE` |
| 日期格式化 | `to_char(ts, 'YYYY-MM-DD')` | `DATE_FORMAT(ts, '%Y-%m-%d')` |
| 当前日期 | `CURRENT_DATE` | `CURDATE()` |
| 模糊匹配 | `ILIKE '%x%'` | `LIKE '%x%'`（依赖 collation） |
| 正则 | `~` / `~*` / `regexp_replace` | `REGEXP` |
| 更新关联 | `UPDATE ... FROM ... WHERE ...` | `UPDATE ... JOIN ... SET ...` |
| 删除关联 | `DELETE ... USING ...` | `DELETE ... JOIN ...` |
| 截断 | `TRUNCATE ... RESTART IDENTITY` | `TRUNCATE TABLE ...` |
| 事务 | `BEGIN; ... COMMIT;` | `START TRANSACTION; ... COMMIT;` |
| 保存点 | `SAVEPOINT` / `ROLLBACK TO` | `SAVEPOINT` |
| 去重取一条 | `DISTINCT ON (col)` | 窗口函数 / `GROUP BY` |
| 生成序列 | `generate_series(1,10)` | 递归 CTE |
| 数组 | `int[]` / `ANY(array)` | 一般用 JSON 或关联表 |

### 5.4 数据类型差异

| 类型 | PostgreSQL | MySQL |
|---|---|---|
| 布尔 | `boolean`，显示 `t/f` | `TINYINT(1)`，显示 `1/0` |
| 自增 | identity / sequence | `AUTO_INCREMENT` |
| 无符号 | 不支持，用 `CHECK` | `UNSIGNED` |
| 枚举 | 独立 `ENUM` 类型 | 列内 `ENUM(...)` |
| JSON | `json` / `jsonb`（推荐 `jsonb`） | `JSON` |
| 数组 | 原生数组 | 一般用 JSON |
| 时间 | `timestamp` / `timestamptz`（推荐） | `DATETIME` / `TIMESTAMP` |
| 文本 | `text` | `TEXT` / `VARCHAR` |
| 金额 | `numeric` | `DECIMAL` |
| UUID | 原生 `uuid` | `CHAR(36)` / `BINARY(16)` |

### 5.5 MySQL 用户最容易踩的坑

1. **反引号和 `SHOW TABLES`**
   PostgreSQL 用双引号或小写标识符，表列表用 `\dt`。

2. **跨库查询**
   PostgreSQL 不能 `select * from otherdb.public.t`。必须连到目标库，或用 schema/外部表。

3. **`AUTO_INCREMENT` / `LAST_INSERT_ID`**
   PostgreSQL 用 identity/serial + `RETURNING id`。

4. **`ON DUPLICATE KEY UPDATE`**
   PostgreSQL 用 `ON CONFLICT ... DO UPDATE`。

5. **`LIMIT offset, count`**
   PostgreSQL 用 `LIMIT count OFFSET offset`。

6. **NULL 排序**
   PostgreSQL 默认 ASC 时 NULLS LAST、DESC 时 NULLS FIRST；MySQL 默认 NULL 在前。需要显式 `NULLS LAST`。

7. **大小写**
   不加引号的 `UserName` 会变成 `username`；跨系统迁移时容易找不到表。

8. **默认隔离级别**
   MySQL InnoDB 默认 RR，PostgreSQL 默认 RC；同一段业务逻辑的可见性可能不同。

9. **DDL 回滚**
   PostgreSQL DDL 可以回滚，但锁是真锁；MySQL DDL 多数隐式提交，不能照搬事务习惯。

10. **没有 `OPTIMIZE TABLE`**
    PostgreSQL 用 `VACUUM`、`ANALYZE`、`REINDEX`、`pg_repack`；`VACUUM FULL` 会锁表。

11. **`COUNT(*)` 没有隐藏计数器**
    PostgreSQL 的 `COUNT(*)` 要扫可见行；大表用估算或预聚合。

12. **`TRUNCATE` 是事务性的**
    可以回滚，但会拿排他锁；和 MySQL 的隐式提交不同。

13. **`GROUP BY` 更严格**
    非聚合列必须出现在 `GROUP BY` 中；MySQL 8 默认也开启 `ONLY_FULL_GROUP_BY`，但历史代码可能依赖旧行为。

14. **`UPDATE JOIN` 写法不同**
    PostgreSQL 用 `UPDATE ... FROM`。

15. **`public` schema 权限**
    PG15+ 默认收紧了 `public` 的 CREATE 权限；新库要显式授权。

16. **`BOOLEAN` 显示为 `t/f`**
    应用解析时不要按 `0/1` 处理。

17. **`JSON` 与 `JSONB`**
    查询/索引优先 `jsonb`；`->` 返回 json，`->>` 返回 text。

18. **`RETURNING` 很好用**
    `INSERT/UPDATE/DELETE ... RETURNING` 可以省一次查询，MySQL 不支持（MariaDB 部分支持）。

19. **备份工具不同**
    `pg_dump -Fc` + `pg_restore`；不是 `mysqldump`。

20. **复制与切换**
    PostgreSQL 看 WAL/LSN，MySQL 看 binlog/GTID；故障切换工具也不同。

---

### 5.6 PostgreSQL 核心概念详解（MySQL 迁移必读：角色、权限、Schema、MVCC、WAL、扩展）

#### 5.6.1 角色（Role）：PG 的"用户"就是角色

MySQL 的用户是 `user@host` 二元组，权限跟着账号走；PostgreSQL 里没有 user/role 之分，统一叫 **role**，是**集群级**对象，与来源 IP 无关。`CREATE USER` 只是 `CREATE ROLE ... LOGIN` 的语法糖。

```sql
-- 创建应用角色：可登录、带密码（MySQL 对应：CREATE USER ... IDENTIFIED BY ...）
create role compassio with login password '<从 secret 取>';
```

- `login`：允许作为用户登录；不带 `login` 的角色只能当"组角色"授予别人，不能自己登录；
- 密码存在 `pg_authid`（仅超管可见）；业务角色密码轮换见 `docs/29`。

组角色（MySQL 没有对应概念）：

```sql
-- 建组角色
create role read_only;
-- 把应用角色加进组（成员自动继承组的权限）
grant read_only to compassio;
-- 组对 public schema 和已有表的只读权限
grant usage on schema public to read_only;
grant select on all tables in schema public to read_only;
```

- `grant read_only to compassio`：角色加入组，之后给 `read_only` 授的权限，`compassio` 自动继承；
- `usage on schema`：没有它连表名都解析不了（报 `relation does not exist`，极具误导性）。

查角色：

```sql
\du+   -- psql 元命令：角色 + 属性（superuser/login）+ 成员关系

select rolname, rolsuper, rolcreaterole, rolcanlogin
from pg_roles
where rolname not like 'pg\_%'
order by rolname;
```

- `pg_roles` 是 `pg_authid` 的公开视图，普通角色可查；
- `rolsuper / rolcreaterole` 是集群级高危属性，业务角色必须为 false（见 3.9）。

#### 5.6.2 权限体系（MySQL 用户最需要重学的部分）

MySQL 权限挂在 `user@host` 上，分 global / db / table 三档；PG 权限**挂在对象上**，层级更细，继承靠 role：

```text
集群级   SUPERUSER / CREATEDB / CREATEROLE      （pg_roles.rol* 属性）
数据库级 CONNECT（能否连库）/ CREATE（能否建 schema）
schema级 USAGE（能否进入）/ CREATE（能否在里面建对象）
对象级   SELECT/INSERT/UPDATE/DELETE（表）/ EXECUTE（函数）/ USAGE+SELECT（序列）
列级     (col) SELECT/UPDATE —— 只授权某几列
```

查看权限（两种等价方式）：

```sql
\dp public.users        -- psql 快捷方式：按表列出 grant 权限

select has_table_privilege('compassio', 'public.users', 'select');
-- 逐个检查：当前角色能否对某对象做某操作，返回 true/false
```

最小权限授权的完整步骤（每步为什么）：

```sql
-- ① 应用角色进入 public schema（没有 USAGE，后面全白搭）
grant usage on schema public to compassio;

-- ② 已存在的表：读写 DML
grant select, insert, update, delete on all tables in schema public to compassio;

-- ③ 序列：自增列的底层是序列，INSERT 需要 USAGE（调用 nextval）
grant usage, select on all sequences in schema public to compassio;

-- ④ 未来新建的表/序列自动授权（否则新表默认无权限，要逐个补）
alter default privileges in schema public
  grant select, insert, update, delete on tables to compassio;
alter default privileges in schema public
  grant usage, select on sequences to compassio;
```

- `all tables in schema` 只覆盖**已存在**的表，`ALTER DEFAULT PRIVILEGES` 才管未来新建的；
- `ALTER DEFAULT PRIVILEGES` 针对**执行者创建**的对象生效：以 `compassio` 身份执行，则只对 `compassio` 建的表生效——常见坑，必要时用 `for role <创建者>` 指定；
- `PUBLIC` 伪角色 = 所有角色；PG15 起 `public` schema 不再默认给 PUBLIC 的 CREATE（见 5.5 第 15 条），新库建表前先显式授权。

审计：谁对哪些表有什么权限（MySQL `SHOW GRANTS` 的对应物）：

```sql
select grantee, table_name, privilege_type
from information_schema.role_table_grants
where table_schema = 'public'
order by grantee, table_name;
```

权限体系与 MySQL 的关键差异：

| 维度 | PostgreSQL | MySQL |
|---|---|---|
| 权限挂载点 | 对象（库/schema/表/列/函数） | user@host 的 global/db/table/column |
| 继承 | role 成员自动继承组权限 | 无继承，权限逐账号授予 |
| schema 层 | USAGE / CREATE 独立授权 | 没有 schema 层 |
| 列级 | 常见用法 | 支持但少用 |
| 查看 | `information_schema.role_table_grants` | `SHOW GRANTS FOR user` |

#### 5.6.3 Schema 与 search_path

- PG 在库内再分 schema，默认 `public`；MySQL 的 database ≈ PG 的 (database, schema) 组合；
- 未限定 schema 的表名按 `search_path` 解析（默认 `"$user", public`）：

```sql
show search_path;                      -- 查看解析顺序
set search_path = compassio, public;   -- 会话级调整；写错 schema 名会"找不到表"
```

- 跨库查询：PG **不能** `select * from otherdb.public.t`（MySQL 的 `db.table` 习惯直接失效），需要时用 `postgres_fdw` 外部表或 dblink。

#### 5.6.4 MVCC / VACUUM / 事务 ID（MySQL undo/purge 的对应物）

MySQL 靠 undo log + purge 线程回收旧版本；PG 靠 **MVCC**：旧版本留在原表，靠 VACUUM 标记空间可复用。新增概念：

- **dead tuples**：被 UPDATE/DELETE 取代的旧版本行，不清理只膨胀；
- **FREEZE / datfrozenxid**：事务 ID 回卷防护，`age(datfrozenxid)` 见第 8 节；
- **autovacuum**：按阈值自动触发的守护进程，不是定时任务。

```sql
vacuum (verbose) public.users;   -- 回收死元组空间；不锁表、不缩文件（空间留给新行复用）
analyze public.users;             -- 刷新统计信息给查询规划器
```

- `VACUUM` 不把空间还给 OS（文件不缩小），只标记可复用；要缩表用 `VACUUM FULL`（排他锁，生产慎用）；
- 长事务会阻止 vacuum 清理，监控 `pg_stat_activity.xact_start`（见 3.3）。

#### 5.6.5 WAL / LSN / 复制（MySQL binlog 的对应物）

- MySQL 复制用 binlog（ROW/STATEMENT/MIXED）；PG 用 **WAL**（预写日志），复制进度用 **LSN** 度量；
- 复制延迟字节数：`pg_wal_lsn_diff(sent_lsn, replay_lsn)`（见 3.5）；
- **logical decoding**（`wal_level=logical`，现网已开）把 WAL 解析成逻辑变更流，对标 MySQL binlog 的 CDC/订阅场景。

#### 5.6.6 扩展（extensions）

MySQL 的能力多靠内置或外部中间件；PG 靠扩展机制，一条 SQL 安装，装在**库级**（各库独立）：

```sql
create extension if not exists pg_trgm;           -- 三元组模糊/相似度索引
create extension if not exists pgcrypto;          -- 加密/哈希函数
create extension if not exists pg_stat_statements; -- 慢查询统计（需 shared_preload_libraries，见 3.7）
```

现网可用扩展见第 6 节第 7 条；`CREATE EXTENSION` 需要目标库有 CREATE 权限且扩展文件在镜像里。

---

## 6. 本集群注意事项

1. **共享集群**
   `pg16-ceph` 同时跑 n8n 和 Compassio。任何重启、参数变更、故障切换都会影响两个业务。变更前确认 n8n 窗口。

2. **连接数**
   `max_connections=100`。Compassio 当前约 9 个连接。不要为了单个应用直接调大；先优化连接池或上 PgBouncer。

3. **异步复制**
   `maxSyncReplicas=0`，故障切换可能丢最近事务。如果业务不能接受，评估同步复制，但要接受写入延迟。

4. **主库位置**
   当前主库 `pg16-ceph-4` 在 worker02。节点维护前先确认主库位置，优先计划内 promote。

5. **备份**
   每日 02:00 全量到 S3，保留 30 天。逻辑 dump 仍建议在重大变更前单独做一份。

6. **证书**
   `pg16-ceph-*` 证书到期时间在 2026-12-26 左右，CNPG 会轮换；监控 `status.certificates.expirations`。

7. **扩展**
   `pg_stat_statements`、`pgstattuple`、`pg_trgm`、`pgcrypto` 可用，但当前只装了 `plpgsql`。启用需要评估重启影响。

8. **监控**
   `enablePodMonitor: false`，当前没有自动抓取 CNPG 指标；需要时再开。

9. **StorageClass Retain**
   删除 Cluster/PVC 后可能留下 Released PV 和 Ceph RBD 镜像，需要人工清理。旧 `compassio-pg` 就是这样处理的。

10. **不要手改配置文件**
    `postgresql.conf`、`pg_hba.conf` 由 Operator 管理；参数走 `spec.postgresql.parameters`。

11. **不要把密码写进命令**
    从 `compassio-db-credentials` / `pg-secret` 取；交互式让 psql 提示输入。

12. **只读查询走 `-ro`**
    报表/分析尽量走 `pg16-ceph-ro`，但要注意备库延迟，不要用于写后读。

---

## 7. 常见故障排查

| 现象 | 优先检查 | 处理 |
|---|---|---|
| 应用连不上 | `pg16-ceph-rw` Endpoints、Pod、DNS | 看 Cluster/Pod/Event，确认主库存在 |
| 密码错误 | `compassio-db-credentials` 与 `DATABASE_URL` | 从 Secret 取，按轮换流程处理 |
| 连接数满 | `pg_stat_activity`、`max_connections` | 杀空闲/长事务，优化池，评估 PgBouncer |
| 锁等待 | `pg_locks`、`pg_blocking_pids` | 找阻塞 PID，`pg_cancel_backend`，必要时 terminate |
| 备库延迟 | `pg_stat_replication` | 查网络、WAL、备库资源 |
| WAL 归档失败 | `pg_stat_archiver` | 查 S3/网络/凭据，避免 WAL 撑满磁盘 |
| 备份失败 | `Backup` CR、Cluster condition | 查 S3、凭据、Operator 日志 |
| 磁盘不足 | PVC、WAL 目录 | 扩存储/清理，先确认备份 |
| 事务 ID 老 | `age(datfrozenxid)` | 检查 autovacuum/长事务 |
| 死元组多 | `pg_stat_user_tables` | `VACUUM`/`ANALYZE`，查长事务 |
| 证书快过期 | `status.certificates.expirations` | 确认 Operator 正常，必要时人工轮换 |
| 主库切换后应用报错 | Service Endpoints、连接池 | 重启 backend，确认 `-rw` 指向新主 |
| 查询突然变慢 | `EXPLAIN`、统计信息、锁 | `ANALYZE`，查计划/索引/锁 |

---

## 8. 附录：常用 SQL

```sql
-- 连接数
select usename, state, count(*)
from pg_stat_activity
where datname = current_database()
group by usename, state
order by count(*) desc;

-- 长事务
select pid, usename, state,
       now() - xact_start as xact_age,
       left(query, 100) as query
from pg_stat_activity
where xact_start is not null
  and now() - xact_start > interval '1 minute'
order by xact_start;

-- 阻塞
select pid, pg_blocking_pids(pid) as blockers,
       wait_event_type, wait_event,
       left(query, 100) as query
from pg_stat_activity
where wait_event_type = 'Lock';

-- 表大小
select relname,
       pg_size_pretty(pg_total_relation_size(relid)) as total,
       pg_size_pretty(pg_relation_size(relid)) as heap,
       pg_size_pretty(pg_total_relation_size(relid) - pg_relation_size(relid)) as idx
from pg_statio_user_tables
order by pg_total_relation_size(relid) desc;

-- 索引使用率
select relname, indexrelname, idx_scan, idx_tup_read, idx_tup_fetch
from pg_stat_user_indexes
order by idx_scan asc;

-- 死元组
select relname, n_live_tup, n_dead_tup, last_autovacuum
from pg_stat_user_tables
order by n_dead_tup desc;

-- 复制延迟
select client_addr, state, sync_state,
       pg_wal_lsn_diff(sent_lsn, replay_lsn) as lag_bytes
from pg_stat_replication;

-- 归档状态
select archived_count, failed_count, last_archived_wal, last_failed_wal
from pg_stat_archiver;

-- 缓存命中率
select datname,
       round(100.0 * blks_hit / nullif(blks_hit + blks_read, 0), 2) as hit_pct
from pg_stat_database
where datname in ('compassio', 'n8n');

-- 事务 ID 年龄
select datname, age(datfrozenxid) as xid_age
from pg_database
order by xid_age desc;
```

各查询要点：

- **连接数**：`where datname = current_database()` 只看本库；按 role+state 分组看谁占着连接、`idle in transaction` 多少；
- **长事务**：`now() - xact_start > interval '1 minute'` 阈值自己定——长事务阻止 VACUUM 和 DDL，比慢查询更优先处理；
- **阻塞**：`pg_blocking_pids(pid)` 直接给出"谁挡着我"的 PID 数组，比对 `pg_locks` 人工关联省事；
- **索引使用率**：`order by idx_scan asc`——**`idx_scan=0` 的索引从未被用过**，是删索引候选（删前用 `pg_stat_user_indexes` 确认没隐式依赖，如唯一约束撑着）；
- **缓存命中率**：`nullif(blks_hit + blks_read, 0)` 分母为 0 时返回 NULL 防除零错误；低于 99% 先查 `shared_buffers` 配置和计划是否走索引；
- **事务 ID 年龄**：PG 的 xid 是 32 位，约 21 亿回卷；`xid_age` 逼近 20 亿就是紧急事件（autovacuum 没在冻数据）——正常库都在千万级。

---

## 9. 相关文档

- `docs/28-复用cnpg-system-PostgreSQL迁移实录.md`
- `docs/29-compassio-PostgreSQL连接与密码轮换.md`
- `compassio-gitops/docs/secrets.md`
- `compassio-gitops/scripts/bootstrap-secrets.sh`

---

## 10. 一句话总结

> Compassio 现在用的是共享 CNPG 集群 `pg16-ceph`。日常连 `-rw`，分析走 `-ro`，永远用 `.status.currentPrimary` 找主库；备份靠每日 S3 + 变更前逻辑 dump；不要把 PostgreSQL 当 MySQL 用，尤其注意跨库、大小写、NULL 排序、`VACUUM`、DDL 锁和异步复制的 RPO。
