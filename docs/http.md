# HTTP 字段

启动前设置 CATALOG_VIEWER_TOKEN、CATALOG_EDITOR_TOKEN 和 CATALOG_PUBLISHER_TOKEN，三个值须各不相同且至少 24 字符。
通过 Authorization: Bearer … 传递凭据。服务监听回环地址时，可直接从同机调用。各角色可用 CATALOG_<ROLE>_ACTOR 绑定稳定业务账号。

| 方法 | 路径 | 输入或作用 |
|---|---|---|
| GET | /healthz | 运行时版本、SQLite 日志模式和当前发布 |
| GET | /v1/profile | 项目场景、查询样例和操作名称 |
| POST | /v1/search | query 对象和可选 observe 布尔值，记录曝光后返回 impression_id |
| POST | /v1/feedback | impression_id、item_id、event |
| GET | /v1/deltas | after、ceiling、limit，游标页只含变更元数据 |
| GET | /v1/releases | 版本、策略摘要和草稿状态 |
| POST | /v1/preview | revision、可选 examples 数组 |
| POST | /v1/ingest | 一个或多个具备 id 和单调 sequence 的 events |
| POST | /v1/stage | policy 对象 |
| POST | /v1/publish | revision、expected_generation、可选校验字段 |
| POST | /v1/rollback | expected_generation、target_generation |
| POST | /v1/operate | command、payload、expected_generation |
| POST | /v1/rehearsals | sheets 数组（sheet_id、preferred、可选 width_cm），返回命中、待补车宽和启用建议 |
| POST | /v1/schedule/activate | rehearsal_id、table（old/new），需 Idempotency-Key |
| GET | /v1/schedule | 当前实际采用的班表和电话核位车数 |
| GET | /v1/audit | after |
| GET | /v1/measurements | generation |

## 试车单预演与班表启用

预演把每张试车单按当前发布的开放泊位判定实际泊位。命中只认实际泊位与单上首选一致：首选写"无位"时，实际也排不进才算命中；预计无位却漏填车宽的单始终记为待补（pending_width），不计入命中。补上的车宽即使够窄、实际排进泊位，因与单上预计不符，仍不算命中。
预演返回 `hits`（准命中张数）、`pending_width`（待补车宽张数）、逐单 `cases` 和 `recommendation`。
预演绑定生成时的发布代次与快照校验和。启用前若确认泊位停用导致发布变化，旧预演即失效，`/v1/schedule/activate` 返回 409，哪怕命中张数没变；重新预演后才能启用。
启用请求带 Idempotency-Key：断线后原单重试读回同一结果，不新增一次换表；换键再启返回 409。新表的电话核位车数等于待补车宽张数，旧表为 0。GET /v1/schedule 可随时查到实际采用的班表和核位车数。

变更请求需指定 Idempotency-Key。同账号使用相同键重放内容会读回原结果。换内容须换键。
输入错误、未授权、版本冲突分别返回 400、401/403、409。错误响应带 error 和 message。
