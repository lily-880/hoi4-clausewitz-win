# c14 规则版总司令：进度与续做（2026-12-17）

## 已完成
- 新模块：`calling/map_geometry.py`（地图省份中心、地形、相邻关系，生成 `tables/province_map.json`）、`calling/staff.py`（参谋计算：兵力比、纵深目标、编组、将领评分、特质顺序）、`calling/world_live.py`（实时读取省份控制方、各国师数）、`calling/doctrine.py`（规则条令：开局编制与每拍例行处理）、`calling/decide_rules.py`（规则版决策入口，不调用大模型）。
- 计划命令支持引用（`@A1`、`@G1`）：同一拍里先建集团军再编集团军群、画线。
- 离线测试：开局命令与用户的部署一致（4 个主攻集团军 + 东普鲁士 1 个、对法 1 个；2 个集团军群；纵深目标 560；41 个联队给装甲最多的集团军）。战役中段：停滞 10 天的进攻线改打价值最高的要地，被拆开的前线段补线（面对包围圈时打包围圈）。
- 实时只读探测通过：师数（波兰 64、法国 115）与省份控制方读取正确，耗时不到 0.1 秒。
- 执行模式阈值：兵力比 ≥1.5 全速（rush），≥1.15 均衡，更低不全线进攻。
- 游戏音乐已关（settings.txt music_volume=0，备份 settings.txt.CC_backup_before_music_off）。

## 进行中
- 规则版第一局：从 `CC_GER_1939_08_14_base` 开始，每 24 小时一拍，最多 45 拍。结果在 `research/claude_live/loop_progress.jsonl`（第 20 行起）和 `research/claude_live/rules/`。

## 下一步
1. 看第一局结果（投降日期、开局命令是否全部成功），修问题，再跑两局取平均。
2. 写 `calling/decide_hybrid.py`：`calling/events.py` 已写好事件检测和选项（进攻停滞、包围圈、本土失地、每周检查），`doctrine` 已有接口 `state["force_target"]`、`state["mode_override"]`、`state["air"]["force"]`。大模型只从选项里选一个，规则校验，失败就用默认选项。
3. 改写提示词（只讲选择题的格式和用兵原则），对比：规则版 / 混合版 / 原版 AI 55 天 / 用户 26 天。
