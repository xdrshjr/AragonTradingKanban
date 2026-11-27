# W2 实施记录（M83 提示词与流程 + 配置）

## 体积实测（2026-11-25，Windows / LF 字节）

| 项 | 字节 | 预算 |
| --- | --- | --- |
| `research_system.md`（v10） | 5,027 | ≤ 5,400 |
| `research_task.md.j2`（未渲染，含全部条件分支） | 4,511 | ≤ 4,600 |
| 最坏组合渲染后 `prompt.md`（八章全开 + 满额 digest 2,046 + 满额 index 2,046 + 4 条 120 B 警告） | ≈ 8,200 | — |
| 最坏组合 schema(18,392+14 估) + system + prompt | ≈ 31,640 | ≤ 31,744 |

余量只有约 100 B，**后续任何文案增量都要先压缩再加**（`test_prompt_budget_depth.py` 守着）。

## 偏离 / 缺陷（须主线与 E 知悉）

1. **系统提示词无法按开关逐字节回退。** `research_system.md` 是按字节复制的静态文件（`snapshot.render_prompt` 不渲染它），
   所以 `QUANT_ENABLED=0` 时它仍是 v10。AC-RD-46 里“提示词与 v1 前逐字节相同”只对**任务提示词 `prompt.md`** 成立；
   v10 系统提示词因此写成“章节 id 与个数以任务提示词『硬性约束』为准（5 章；有量化资料时 8 章）”，两种模式都不自相矛盾。
   若要连 system 也逐字节回退，需要另存一份 v9 文件并由 `render_prompt` 选择（改 snapshot.py，主线决定，本期未做）。
2. **`test_workflow_budget.REQUIRED_HEADROOM` 由 3 KiB 改为 512 B。** 该断言用的是**未渲染**模板且固定 3 KiB 余量，与 spec §9.4
   重定的“渲染后最坏组合 ≤ 31,744 B（余量 1 KiB）”口径冲突；精确口径由 `test_prompt_budget_depth.py` 接管。
3. **`has_depth` 与 spec §9.3 原文不同。** §9.3 写 `has_depth = has_quant_pack or has_news`，RV-3 的单一闸门则要求“八章只由 `quant.version` 决定”。
   按 RV-3 实现：`has_depth = quant.version == "quant/v1"`（含 `status=unavailable`）；`has_news` 还要求 `news.status != "unavailable"`。
   于是量化异常时任务提示词仍宣告八章（但不列 `quant.md`、不要求写技术面 / 综合研判解读块）。
4. **助手提示词 `workflow_assist_system.md` 升到 v3**（“五个固定章节”改为“五个核心章节 + 三个可选章节”），`test_prompt_discipline` 的期望版本同步。
5. **内置流程节点数 6→8 步**：新增 `n_builtin_news`、`n_builtin_outlook`，S2 并入 technicals 章；编译后 key 为 S1..S8 + G1（G1 位于 S4 之后）。
   `ensure_builtin` 按内容哈希滚动升级（既有机制），名称 `标准五段式研究` 与模板 id 未改，避免牵动库内引用与前端文案。
   三个新节点的 prompt 都写明“没有 news.md / quant.md 则跳过”，保证 `QUANT_ENABLED=0` 下内置流程仍然合理。
6. **前端镜像（F 负责）**：`contracts/workflow.json` 现为 `version: 2`，`sections` 变 8 项（带 `optional`）、`files` 变 6 项、`valuation.label` 改“估值与相对位置”；
   `web/lib/workflow/contract.ts` 的 `SectionEntry` 需加 `optional?: boolean`，`canvasModel` 的章节覆盖提示对 optional 章节显示“可选（缺省按默认协议完成）”，
   `web/tests/workflow.contract.test.ts` 与 `workflow.*.test.tsx` 里按“五章”写死的断言要同步。
7. 主线接线：`snapshot.render_prompt` 需 `template.render(..., **depth_flags(snapshot))`（`app/services/prompt_flags.py`）。
   `workflow_views._prompt_baseline_bytes()` 仍按未渲染文件大小估算，预览 `bytes` 因而自然上升（已核对示例流程仍在限额内）。
8. **操作事故**：调试时误用过一次 `git stash` / `git stash pop`（用来对比基线失败），其间工作树被短暂还原；`pop` 干净完成、`stash list` 为空、`git status` 显示其它实施者的改动均在。
   若有人在那几秒内保存过文件，请自查是否丢失。
