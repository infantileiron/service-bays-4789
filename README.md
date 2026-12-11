# 霜渡道班·除雪车检修泊位交班

霜渡道路队 7 名调度员在除雪预警前安排停机检修。单车最早可用的泊位会把同一路线的车辆一起停下，共用液压架也不允许重叠。主管记录确认停用的泊位，重排需复核的派工。

交接结果为保有路线值守能力的除雪车检修派工时间表。

## 本地运行

使用 Python 3.11.2。应用只依赖标准库，SQLite 以 WAL 模式保存状态。
在新数据文件上运行演示。命令接受 JSON 文件，也可使用 `-` 从标准输入读取。

```sh
export CATALOG_DB=data/example.sqlite3
python3 -m app seed
python3 -m app demo
python3 -m app --actor demo-viewer --role viewer search examples/query.json
python3 -m app --actor demo-viewer --role viewer search examples/dirty-query.json
python3 -m app operate examples/operation.json --key sample-operation
python3 -m app --actor demo-viewer --role viewer search examples/after-query.json
python3 -m app deltas --limit 4
python3 -m unittest
```

正常样例首条结果为 `BAY-17`。异常样例命令报告结构化输入错误。
可在已配置 pytest 的测试环境中运行 `pytest -q`。

## 业务流程

- 06:20 导入北岗班次和检修类别。
- 06:30 查计划内更换矿料筛的可用工位。
- 06:45 两辆同路线车分散停机。
- 07:15 给确认的工位时间锁定派工。
- 07:20 带班员标记 BAY-17 检修停用。
- 07:25 重新编排早班和待改派工单。

## HTTP 服务

通过环境变量传入三枚不同、长度至少 24 位的 ASCII 令牌。
`viewer` 可查询和反馈，`editor` 可导入和预演，`publisher` 可发布、回滚和审计。
`CATALOG_DB` 指定本地 SQLite 文件。`CATALOG_PORT` 可覆盖 Compose 的宿主机端口。

```sh
export CATALOG_VIEWER_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
export CATALOG_EDITOR_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
export CATALOG_PUBLISHER_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
docker compose up --build -d
```

默认 Compose 端口为 19843，健康检查为 `/healthz`。本地可运行 `python3 -m app serve --seed`。
可用接口见 [HTTP 字段](docs/http.md)，上线与回滚规则见 [变更发布](docs/releases.md)。

## 试车单预演与备用班表启用

启用备用检修班表前，先拿当班试车单预演。命中只认实际泊位与单上首选一致；预计无位却漏填车宽的单始终记为待补，不计入命中——补上的车宽即使够窄、实际排进泊位，因与预计不符也不算命中。预演返回准命中张数、待补车宽张数和启用建议。

```sh
python3 -m app --role editor --actor lead rehearsal examples/rehearsal-90.json
python3 -m app activate examples/activate-new.json --key enable-1
python3 -m app --role viewer --actor duty schedule
```

题述 90 张单的预演结果是 60 张命中、15 张待补车宽、15 张确认进不去（不是 90 张命中）。值班室接得下 15 通核位电话时，建议启用**新表**抢出提前半小时开工，新表需电话核位 15 辆；旧表零电话但放弃提前开工。
预演绑定发布代次与快照校验和：启用前确认泊位停用会让旧预演失效（返回冲突，哪怕命中数没变），需重新预演。启用是幂等的，断线原单重试不新增换表，`schedule` 可查到当时实际采用的班表和电话核位车数。
五名调度员并发预演 90 张单时，从送单到拿回结果的第 95 百分位用时不超过 0.12 秒（见 `tests/test_rehearsal_service.py` 与 HTTP 版 `tests/test_entry_points.py`）。

## 目录结构

```text
app/                  Python 应用入口、命令和 HTTP 服务
  access.py           三角色授权与请求身份
  cli*.py             JSON 子命令、输入解析和错误退出
  http_api.py         ThreadingHTTPServer 与请求并发上限
  protocol.py         版本化 HTTP 路由及 JSON 请求边界
  db.py / schema.py   SQLite WAL 初始化、事务和表约束
  inventory.py        有序输入、软撤回与草稿快照
  postings.py         版本化倒排词项及增量更新
  releases.py         发布代次、校验与回滚
  release_checks.py   样例预演及校验签名
  search.py           请求读取固定代次并分发给领域引擎
  mutations.py        在同一事务内执行领域操作和重新发布
  feedback.py        曝光与反馈登记
  journal.py         幂等回执和审计事件
  rehearsals.py      试车单预演落库、失效校验和班表启用
  domain/            本业务查询、写入规则与演示数据
    contracts.py    项目约定、演示数据和可用操作
    engine.py       在线检索、推荐或答案选择
    workflow.py     业务变更校验及生成记录变更
    shifts.py        查询和写入共用的业务规则
    rehearsal.py    试车单命中/待补判定与班表启用建议
tests/               unittest 业务规则、并发、发布与端到端测试
examples/            正常查询、异常查询和上线操作 JSON
docs/                HTTP 合约和发布运行说明
Dockerfile           固定到 Python 3.11.2 的基础镜像
compose.yaml         API 服务和 SQLite 命名卷
requirements.txt     空依赖清单
pyproject.toml       工程元数据和可选 pytest 发现配置
```
