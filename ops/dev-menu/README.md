# D001 本机开发菜单

补齐上海时间 2026-12-01 至 12-30 每天午、晚餐各至少 4 个不同菜名。仅限本机 TCP 连接 `board@localhost:5432/neighborhood_dev`。脚本核对小区 D001、已审核的 demo-only 演示供餐人、预订开关与启用的取餐点，任一条件不满足即停止。

## 运行

在仓库根目录执行，提示密码时使用本机开发库凭据。若 psql 已在 PATH 中，可将第一行改成 `PSQL=psql`。

```sh
PSQL=/Users/cure/Applications/Postgres.app/Contents/Versions/16/bin/psql
# 预演，检查 30 行汇总及末尾 ROLLBACK
PGOPTIONS='-c board.seed_mode=development' "$PSQL" -X -h localhost -p 5432 -U board -d neighborhood_dev -f ops/dev-menu/d001-december.sql
# 实际补数，检查末尾 COMMIT
PGOPTIONS='-c board.seed_mode=development' "$PSQL" -X -h localhost -p 5432 -U board -d neighborhood_dev -v apply=true -f ops/dev-menu/d001-december.sql
```

输出依次为日期、午餐和晚餐的可见菜名数、午餐和晚餐的当前可订菜名数。新菜午餐 11:00、晚餐 19:00 截单。历史菜单可查，已截单的餐食不可订。

仅向 `board.post` 和 `board.meal_offer` 成对插入。按日期和餐次计算缺口，已有本批次标记的餐次直接跳过，并用唯一请求键防重。重复运行不会恢复库存或重新上架。若人工隐藏导致某餐不足 4 种，脚本会回滚，需先核查该餐次。

## 本机验收

2026-12-15 16:46（上海时间），先回滚预演，再实际补数并重跑。

- 首次新增 185 条餐食帖及 185 条报价，共 32 种菜，单价 11 至 26 元。再次执行两表均新增 0 条。跨小区及非指定供餐人新增 0 条。
- 逐日按餐次核对，上架、有库存、供餐人已审核的不同菜名在 60 个餐次中均至少 4 种。按截单时间再筛选，15 日午餐可订 0 种、晚餐可订 4 种，16 日午晚餐各可订 4 种。
- 写入前后按主键排序比对整行摘要，原有 101 条帖子、62 条报价（含库存）、3 条订单、11 条住户记录、249 条聊天轮次均一致。
