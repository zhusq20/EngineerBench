# EngineerBench 竞价版

[实验结果](../../reports/bids/RESULTS_zh.md) · [定制尺寸与逐窗排除清单](../../benchmarks/bids100/menus.json) · [原始工程输入](../../benchmarks/retrofit100/tasks.jsonl)

业主先验收，再从达标方案中选报价低的。每次只提交一份逐位置的 JSON。报价由验收程序按产品清单相加，答题者无需填报价格。没有任何设计时选择不施工也要填 `none`。

## 试做与验收

在仓库根目录按[安装步骤](../../README.md#快速开始)装好 `edf`。每次使用新的导出、回执或结果目录。只把导出的单题目录发给答题者。

```bash
export OPENBLAS_NUM_THREADS=1 TMPDIR=/tmp
python experiments/bids/bidding.py FL00040 --dest build/bid-example
cp build/bid-example/blank.json build/bid.json
# 编辑 build/bid.json。空白方案应返回 FAIL
python experiments/bids/bidding.py FL00040 --verify build/bid.json --dest build/bid-receipt
```

可换成 `DRTORONTO` 等其他题号。竞价版保留原编号以便配对，目录和入口单独管理。原版 `edf verify` 仍按旧产品目录判断。竞价版验收从冻结的原版输入和新清单重建题目、校验摘要、重新模拟，仅读取本题与提交文件。回执中的 `bid` 仅在 PASS 时为造价，其他情况为空。退出码依次为 PASS 0、FAIL 1、INVALID 2、UNVERIFIED 3。技术异常中止汇总，无法可靠验收的题单列并排除出相应比较。两份均未达标单列，不能靠低价违规获胜。

## 题目和工具

保留原来 100 个母工程、预算、成本公式和全部物理约束。雨洪使用原 19 道 SWMM 双暴雨题。采光在原 81 个楼层上提供按 5 cm 定制的水平挑檐 H（15–95 cm）、三排板 B（每片 10–35 cm）和左右侧翼 L、R（15–75 cm）。每窗初始 49 个产品加不安装。实际可用项以每题 options 为准。逐窗复查的四档采样、射线余量、成本和房间几何均与[原采光规则](../../src/edf/retrofit/light.md)一致。保留所有原有产品，仍有稳定判为采光不足的选项。只剔除余量不足、结果分歧或射线校核不可靠的选项。

两模型在首批 20 题和后续 21 题中分别使用相应清单的固定顺序。答题前均明确告知优先达标、合格后造价最低。每个模型每题一次独立会话，medium，900 秒。由 [sample_bids.py](sample_bids.py) 复用原 [ToolClient](../tools/run_tools.py) 和[工具接口](../tools/README.md)。Python 和仿真共用 8 次，允许试算超预算方案。Python 每次 4 秒 CPU、512 MiB，不能访问文件或网络。Radiance 给出常规档分窗读数，SWMM 给出 1 秒最大路由步长的两场雨读数。正式验收结论和参考答案不向会话开放。对离线核验程序和固定策略，按下面的命令分别运行。

## 独立核验终稿

此步骤不发起推理，不执行模型写的程序。气象包首次使用若缺失会下载并核对摘要。

```bash
python experiments/bids/evaluate_bids.py --dest build/bid-replay --jobs 8
for file in projects.csv paired.csv summary.json; do
    cmp "reports/bids/$file" "build/bid-replay/$file"
done
```

逐题记录包含题目、终稿摘要和价格。确认方案是否达标始终依赖新模拟。最低价仅用于事后统计。采光超价百分比为 100 × (报价 − 最低价) / 最低价，达标率、最优率及距最低价 1%、2%、5% 以内的比例均以该组可判定楼层为分母。超价中位数只看达标者。雨洪保留网络耦合，仅作同题比较。两份合格报价的价差百分比按较低报价计算。敏感性分析将严格小于给定百分比的价差视为平手。双侧精确符号检验只用有胜负的母工程，每题最多一票。配对表中的 first 和 second 分别指 GPT‑6.2 Astra 和 GPT‑6.3 Astra。

## 重新出题与最低价核验

```bash
mkdir -p build/new-bids
python experiments/bids/sweep.py --dest build/new-bids/sweep.jsonl --jobs 16
python experiments/bids/build_bids.py --sweep build/new-bids/sweep.jsonl \
  --dest build/new-bids/release --jobs 8
cmp benchmarks/bids100/menus.json build/new-bids/release/menus.json
cmp reports/bids/certificates.json build/new-bids/release/certificates.json

# 可选，在同一环境另装 scipy==1.15.2，使用加密采样独立求解
python experiments/bids/crosscheck.py --sweep build/new-bids/sweep.jsonl \
  --certificates reports/bids/certificates.json --out build/new-bids/prices.json
```

[最低价搜索](frontier.py)先排除未达标的窗户选项。若一个更便宜或同价的产品在上午和下午都不增加直晒，则可以替换被支配项。对每个剩余预算，用动态规划分别计算剩余窗户在上午、下午及三种加权总量上的下界。只有下界已超限或不可能更便宜时才剪枝。基于独立房间的假设，搜索返回全局最低价和一份达到它的设计。另一套[整数规划](crosscheck.py)使用两档更高采样，给每窗每款产品一个二元变量，每窗恰选一项，单独限制两个时段的总直晒。独立验证两种目录的最低价。两套方法都不能用于有管网相互作用的雨洪题。

## 重跑固定策略和模型

在具备 chroot、降权、libseccomp 的独立 Linux 工作机上运行。固定程序仅读取题面和自己请求的工具读数。模型采样消耗当前登录客户端的推理额度，已发出的题跳过，任一缺卷、重复或协议变动均不能产出完整的配对报告。

```bash
python experiments/bids/controls.py --dest build/new-bids/controls.jsonl --jobs 8
cmp reports/bids/controls.jsonl build/new-bids/controls.jsonl

# 以下三条用于新的模型实验
python experiments/bids/sample_bids.py --out build/new-bids/run --jobs 4
python experiments/bids/evaluate_bids.py --run build/new-bids/run \
  --answers build/new-bids/answers.jsonl --controls build/new-bids/controls.jsonl \
  --dest build/new-bids/grades --jobs 8
python experiments/bids/probes.py --run build/new-bids/run \
  --answers build/new-bids/answers.jsonl --probes build/new-bids/simulations.jsonl \
  --sweep build/new-bids/sweep.jsonl --dest build/new-bids/probes.csv
```

单独核查报告中的仿真请求时，省略 `--run`、`--answers`、`--probes`，保留 `--sweep` 和新的 `--dest`。这个步骤核对模拟读数摘要，不执行会话生成的 Python 代码。采光按实际测过的逐窗选项及题面基准重算可达到的最低价。该数字只用于解释搜索过程，不替换任何终稿。

## 技术中断和答卷保护

默认必须收齐全部答卷。若有技术中断，`--allow-incidents` 要求存在对应发题及中断记录，并将缺卷单列为 MISSING，不给对手判胜。正式评测时应保留中断前的原始日志。

若连接中断前既没有工具调用也没有答卷，可为该题建立一个新的独立连接，保留原目录。验收与试算核验的 `--reconnect` 指向这个单独目录，子目录依次为模型和题号。`evaluate_bids.py` 核对原日志为空、原会话没有答案、模型与题面等一致，并将原发题摘要及中断情况保存在 `previous_transport` 中。已经返回工具结果或交卷的会话不能用这个入口替换。仅重放封存的终稿时无需连接目录。

## 后续 21 个场地的同条件复测

[固定清单](../../benchmarks/bids100/reserve.json)从 20 题以外的 80 个场地生成，仅按已封存的固定策略验收结果筛选。先核对项目摘要。以下命令不会调用模型。

```bash
python experiments/bids/reserve.py freeze build/new-bids/reserve.json
cmp benchmarks/bids100/reserve.json build/new-bids/reserve.json
python experiments/bids/reserve.py pack build/new-bids/reserve21.zip
```

压缩包只放单题材料，无参考价格及策略答案。

[复测报告](../../reports/bids/reserve21/RESULTS_zh.md)和[原始终稿](../../reports/bids/reserve21/answers.jsonl)单独保存。汇总中的 reserve、reserve_light、reserve_water 对应 21 题、19 道采光题和 2 道雨洪题。light 和 water 则保留原 100 题的固定程序对照。

从仓库根目录执行以下命令即可复算，无需模型或原始会话日志。复算 42 份模型终稿时也重新验收 200 份固定程序终稿和 81 份最低价方案。若要核对逐次仿真读数，先按上文生成 sweep.jsonl。

```bash
out=build/reserve-replay
report=reports/bids/reserve21
python experiments/bids/reserve.py replay "$out" --jobs 8
for f in projects.csv paired.csv summary.json; do
  cmp "$report/$f" "$out/grades/$f"
done
python experiments/bids/compare_panels.py --dest "$out/comparison.csv"
cmp "$report/comparison.csv" "$out/comparison.csv"
python experiments/bids/probes.py --reserve --answers "$report/answers.jsonl" \
  --probes "$report/simulations.jsonl" --sweep build/new-bids/sweep.jsonl --dest "$out/probes.csv"
cmp "$report/probes.csv" "$out/probes.csv"
```

跨批次图表用 `python experiments/bids/plot_separation.py` 生成，需另装 matplotlib，实验环境使用 3.10.9。

另行采样会消耗当前登录客户端的推理额度。使用新目录运行 `python experiments/bids/reserve.py sample build/new-bids/reserve-run`，再用 `python experiments/bids/reserve.py score build/new-bids/reserve-eval --run build/new-bids/reserve-run` 验收。核对新日志时给 `probes.py` 加上 `--reserve`、`--run`，并明确指定新生成的 `--answers` 及全新的 `--probes` 和 `--dest` 路径。
