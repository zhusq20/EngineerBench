# 用工具做设计，一次交卷

[结果与逐题数据](../../reports/tools/RESULTS_zh.md) · [直接回答的原实验](../oneshot/README.md)

## 题目和条件

使用上次按领域抽出的首批 20 道开发题，16 道采光，4 道雨洪。题号和顺序在 [collect.ordered_ids](../oneshot/collect.py) 中固定。本次比较同一模型 gpt-6.2-astra、同一推理强度 medium、相同的英文 [brief](../agents100/protocol.py)。这份摘要有材料和设备选项、造价、预算、场地几何、未改造的性能与验收目标。三个条件均要求交一份逐位置选择的 JSON。

| 条件 | 模型在交卷前可以做什么 | 取样方法 |
|---|---|---|
| direct | 只读题和作答 | 使用上次同模型同题的原始回答，重新验收 |
| python | 自行编写、运行 Python 并查看结果 | 每题一次新会话 |
| physics | 自行运行 Python 和该领域的工程仿真，查看读数 | 每题一次新会话 |

工具组沿用相同系统指令，题面最后一句按条件列出可用工具和次数。使用 Codex CLI 0.177.4 的 stdio 接口，每道题使用单独的临时会话，不接入工作目录、通用终端、搜索或外部应用。客户端核对模型配置和推理强度，拒绝模型切换。只有[注册过的两个工具](workbench.py)可能收到请求，模型可以不调用。工具组每题上限 900 秒，最多执行 8 次工具调用。两种工具共用次数，程序报错也计一次。超过次数后拒绝执行。模型没有见到过往对话、其他场地、达标样例、预计算响应表或正式验收记录。

## 工具能看到什么

**python_calc** 在独立子进程中运行模型给出的 Python 3.10 代码，返回打印结果和可选变量 `answer`。每次执行重建解释器，预先提供题目的 O、X、B、A、T，含义见工具定义。P 是本题历次 Python 输出，在 physics 条件下 M 另存本题此前主动请求的仿真读数。每次 4 秒 CPU、512 MiB 地址空间、10 秒进程时限、最多 3,000 个打印字符和 4,096 字节的序列化结果。不能访问文件、开网络连接或启动其他进程。

**simulate** 针对模型自己给出的一个配置重新做物理计算，只要求每个位置的产品代码有效，允许试算超预算的配置。

- SWMM 计算两场雨，最大路由步长为 1 秒，返回每场雨的峰值、体积、溢水和期末存水。正式验收还要检查 0.5 秒步长和数值稳定性。
- 住宅按独立房间运行 Radiance 和几何遮挡计算。返回逐窗上午、下午直晒计数、射线差异和常规采光计数。采光程序同时计算两档，只向模型展示常规档。正式验收还看加密档，检查逐房采光和全层两个时段的直晒总量。同一题已测过的窗户与产品组合可以复用，跨题不共享。

两种工具都不调用正式验收函数。工具没有返回奖分、验收结论、失败诊断、剩余预算或设计建议。模型可以根据题面目标自行判断、调整设计。只收取一条用户消息后的唯一最终回答。不从工作草稿或工具记录中选优。模型技术中断保留发题记录，自动续跑跳过已发出的项目。样本不完整时汇总程序会停止。

## 离线验收已保存的答卷

从仓库根目录按主 README 安装。下面的步骤只处理封存的 JSON，不执行模型程序、不开模型会话。天气包缺失时会从题库指定的来源下载并校验。选择新的输出目录。

```bash
export OPENBLAS_NUM_THREADS=1
python experiments/tools/assess.py --answers reports/tools/answers.jsonl \
  --dest build/tools-replay --jobs 8
cmp reports/tools/projects.csv build/tools-replay/projects.csv
cmp reports/tools/summary.json build/tools-replay/summary.json
```

验收在独立临时目录进行，仅读取冻结题库和气象输入。逐题成绩来自与 `edf verify` 相同的入口。每份最终文本原样保存，错误 JSON、未知产品、资金或用地超限都计失败。INVALID 中止汇总，UNVERIFIED 单列并排除出配对比较。验收回执和原生证据写到 `evidence.zip`，内部目录与答卷行号一一对应，从 0000 开始。

## 独立采样与审计

以下步骤会使用已登录客户端的推理额度。仅在可丢弃的独立 Linux 工作机上运行模型程序，需要 chroot、降权和 libseccomp。复用已有运行目录会跳过已经发出的题。首次运行使用空目录。

```bash
export OPENBLAS_NUM_THREADS=1
python experiments/tools/run_tools.py --jobs 4 --out build/new-tools
python experiments/tools/assess.py --run build/new-tools \
  --answers build/new-answers.jsonl --dest build/new-grades
```

可选的工具复核步骤需要运行目录和已知来源的本地日志。它会在相同隔离条件下重新执行工具调用，把每次输出与原始日志对照。程序超时、无序集合的打印顺序等可能造成重放差异。复核不会改变已提交的答案。

```bash
python experiments/tools/check_calls.py --trusted-run build/new-tools \
  --dest build/tool-audit.json --jobs 6
```

有原始运行目录时，可单独比较模拟过的配置和最终提交。该命令仅读取日志，不执行模型代码。

```bash
python experiments/tools/design_use.py --run build/new-tools --dest build/design_use.csv
```

`whole_design` 表示终稿与某次试算完全相同。`known_window_options` 表示整套组合没有试算过，但每扇施工窗都在原位置测过该产品，不施工的窗户有题面给出的基准值。这一分类只说明工具结果中出现过哪些选项，不能直接判断模型采用了何种求解算法。雨洪存在管网耦合，未试过的组合始终标成 `new_network`。

## 不用大模型的采光对照

[固定程序](window_control.py)用六次仿真和一次 Python 组合计算，试算所有 81 个楼层。每个场地的终稿在正式验收前固定。条件与结果见[报告](../../reports/tools/RESULTS_zh.md)。程序在 Linux 工作机上使用同一 Python 沙箱，需要与工具采样相同的隔离条件。

```bash
export OPENBLAS_NUM_THREADS=1
python experiments/tools/window_control.py --dest build/window-control --jobs 8
cmp reports/tools/windows.csv build/window-control/windows.csv
cmp reports/tools/window_answers.jsonl build/window-control/answers.jsonl
```
