# c15 混合版总司令：决策入口已写好（2026-12-17，云端续做）

用户本机的 Claude 额度到了 5 小时上限，这一步在云端完成：只写代码、离线测试，没有碰游戏。代码在分支 `cloud/c15-hybrid`，还没合进 main。

## 已完成（对应 c14「下一步」第 2、3 条）
- `calling/decide_hybrid.py`：混合版决策入口，用法和规则版一样：
  `python -I scripts/commander_loop.py --decider decide_hybrid --hours 24 --event-hours 24`
  - 每一拍先用 `events.detect` 找事件（进攻停滞、包围圈、本土失地、每周例行检查）。开局那一拍不问大模型，由规则部署。
  - 有事件时只调用一次大模型，把本拍所有题目（最多 6 道）一起发出；消息由程序按固定格式生成：玩家方针 + `events.situation` 态势摘要 + 题目和选项 + 回答格式。
  - 大模型只回答「题号 + 选项编号 + 理由」。编号不存在、没作答、格式错、调用失败、没配置密钥，一律用规则默认选项，整拍照常由规则跑完。
  - 选中的效果写进规则状态，由条令执行：改目标 → `force_target`；改执行模式 → `mode_override`；空军改配属 → `air.force`。集中进攻（包括「打挡路的省」）和加大夺回本土，展开成逐师命令（沿用 `decide_llm.expand_assaults` 和 `decide_rules.retake_orders`），每条都过输出合约检查。
  - 每道题问过后记进 `state["asked"]`，冷却期内不再重复问（冷却时间在 `events.py`）。
  - 每拍记录写到 `research/claude_live/hybrid/hybrid_<时间>.json`：发出的消息、回答、每道题最后选了什么、是谁选的（大模型或规则默认）、计划命令和逐师命令。
- `calling/hybrid_prompt.md`：新的系统提示词，只讲选择题的回答格式和通用用兵原则，不针对任何国家或省份。
- `calling/tests/test_decide_hybrid.py`：7 个离线测试，用 `research/rules_fixtures` 里的开局和 9 月 11 日两个存档快照，假大模型、假实时世界，全部通过：
  - 回答解析：合法、编号不存在、未知题号、重复作答、乱码；
  - 开局不调用大模型；
  - 战役中段只调用一次，消息格式固定，同样的题下一拍不再问；
  - 选「改打某要地」后，条令真的画出指向该要地的新进攻线；
  - 选「集中进攻挡路省份」后产生逐师进攻命令；
  - 调用失败、没有密钥时按规则跑完；
  - 全部用默认选项时，计划命令与纯规则版完全一致。

## 离线测试里看到的情况（9 月 11 日快照）
- 有 3 道「进攻停滞」题：第 2 集团军（目标 362，13 天没推进，只差 1 个省）、第 4、第 5 集团军（目标 3544，8 天没推进）。
- 第 2 集团军选「集中进攻挡路省份」时，362 周围已有 10 个师在进攻，只多派出 1 个师，另有 12 个师在别的战斗里。说明这种情况下真正缺的不是兵力，规则默认（维持）也合理。

## 已知的旧问题（不是这次引入的）
- `calling/tests/test_decide_llm.py` 有 5 个测试报 `KeyError: 'stance'`，测试数据没跟上 `decide_llm` 的改动。

## 下一步
1. 在用户电脑上看规则版第一局的结果（`research/claude_live/loop_progress.jsonl` 第 20 行起、`research/claude_live/rules/`），这些只在本机，云端看不到。
2. 合并分支：`git fetch origin && git merge origin/cloud/c15-hybrid`（本机有未提交改动时先提交）。
3. 规则版跑满 3 局取平均后，用 `--decider decide_hybrid` 跑 3 局，对比：规则版 / 混合版 / 原版 AI 55 天 / 用户 26 天。混合版要明显好于规则版，才说明大模型那部分有价值。
4. 看 `research/claude_live/hybrid/` 里大模型每道题怎么选、理由是否站得住，再调提示词和选项。
