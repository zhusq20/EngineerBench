# EngineerBench

给定一段城市排水管网，怎样在面积预算内布置雨水滞留设施，减少暴雨外排？给定一间房和一年的气象数据，怎样安装遮阳板，既减少直晒又保留采光？

EngineerBench 将公开工程资料转换为改造任务。答题者提交 JSON 设计方案，评测程序 `edf` 检查施工约束，再用 SWMM 或 Radiance 重新模拟并判定是否达标。生成题目和验收方案都无需调用大模型或人工打分。

[题面预览](docs/tasks.md) · [场地与题号索引](reports/site_catalog.csv) · [数据来源与筛选过程](reports/SCALE_zh.md) · [示例方案](examples/)

## 当前进度

截至 2026 年 12 月 17 日，已生成 **1,027 个场地组、2,840 道开发题**。同一场地可以有多道关联题。尚未划分独立测试集，也未评测大模型或智能体。

| 领域 | 工程资料 | 场地组 | 题数 | 设计任务 |
|---|---|---:|---:|---|
| 城市雨洪 | 荷兰 Loenen、Tuindorp 原生管网 | 2 | 5 | 控制溢流、外排体积或峰值，修订选址 |
| 城市雨洪 | 加拿大 29 座城市的市政管段 | 29 | 85 | 布置生物滞留设施，在场地退出后调整方案 |
| 建筑采光 | 多伦多大学 DA 200 教室三维模型 | 1 | 3 | 遮阳、改善眩光、满足净空要求 |
| 建筑采光 | 瑞士住宅平面图重建的单室模型 | 995 | 2,747 | 布置挑檐、侧翼或多排遮阳板 |

原始六题的 [14 次复算](reports/replay.md)均符合预期。新增 2,834 题各用一份达标方案和一份合法但未达标的方案独立复算，共核验 [174 份雨洪回执](reports/water_audit.json)和 [5,494 份采光回执](reports/light_audit.json)。这些检查验证了评测程序，题目难度和模型通过率仍待测量。

**数据范围。** 其中 3 个场景、8 道题采用原生管网或原始建筑三维模型。其余题目基于真实管道记录或房间几何重建，使用统一的边界条件。模拟结果未经现场校准和施工审查。采光占 2,750 题，雨洪占 90 题，比较模型时建议先按场地平均，再分领域报告结果。

## 快速开始

仓库包含代码、示例方案和核验报告。原始数据、生成的题包和模拟输出保留在本地。首次构建会联网下载所需资料并核对 SHA-256。支持 Python 3.10–3.12，已在 Linux x86-64、Python 3.10 上验证。SWMM 和 Radiance 随依赖安装。

```bash
git clone https://github.com/zhusq20/EngineerBench.git
cd EngineerBench
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
export OPENBLAS_NUM_THREADS=1 TMPDIR=/tmp
```

### 试做一道雨洪题

以下命令构建雨洪扩展题，导出 [Abbotsford 题面](docs/tasks.md#caabbotsford-v)，再验收[示例方案](examples/CAABBOTSFORD-V.json)。该题要求总外排体积不超过 469 m³。示例选择三处设施，将外排体积从 583 m³ 降到 421 m³，预期输出 `PASS` 及回执路径。

```bash
edf batch --domain water --jobs 8
edf export CAABBOTSFORD-V build/export/CAABBOTSFORD-V
cat build/export/CAABBOTSFORD-V/TASK.md
edf verify CAABBOTSFORD-V examples/CAABBOTSFORD-V.json
```

导出目录必须为空或尚未创建。打开其中的 `TASK.md`、`RULES.md` 和 `task.json` 查看目标、候选地点、面积预算和基准值。将自己的方案另存到题包目录外，替换 `edf verify` 的最后一个参数即可。

### 构建采光题并核验两批结果

[瑞士住宅示例](docs/tasks.md#ch00017-h)要求直晒测点小时减少至少 22%，同时保留至少 93% 的达标采光测点小时。[示例方案](examples/CH00017-H.json)在窗顶安装一排出挑 75 cm 的水平板。

```bash
edf batch --domain light --jobs 12
edf export CH00017-H build/export/CH00017-H
edf verify CH00017-H examples/CH00017-H.json
python scripts/audit_batch.py --jobs 6
```

也可用 `edf batch` 一次构建两个领域。按机器配置调整 `--jobs`。若只构建一个领域，核验时加上 `--domain water` 或 `--domain light`。每批的题库、共用输入、清单和验收证据分别位于 `build/batch/<domain>/` 下的 `tasks.jsonl`、`assets/`、`manifest.json` 和 `private/`。详见[雨洪规则](src/edf/batch/water.md)和[采光规则](src/edf/batch/light.md)。

### 补齐原始六题并重建总索引

原始六题使用单独的构建流程。为场景转换和并行模拟预留约 5 GB 空间。完成上面两批题目的构建与核验后，执行以下命令即可复现完整索引。

```bash
edf build --jobs 3
python scripts/replay.py --jobs 3
python scripts/inventory.py
pytest -q
```

- `edf build` 支持 `--domain water` 或 `--domain light`。普通构建可复用已校验的对照，`--fresh` 会重新编译、模拟并覆盖对应题包。
- 从 `build/tasks/R1/TASK.md` 查看原始题面。可用 `edf verify R1 examples/rain.json` 或 `edf verify D1 examples/shade.json` 单独验题。
- `scripts/replay.py` 对六题各复算一份正例和一份反例，另测两份额外方案，生成[复算摘要](reports/replay.json)。`scripts/inventory.py` 核对题库与报告摘要后更新场地索引。缺少对应题包时，`pytest` 会跳过相关集成测试。
- `edf --root /path/to/run build` 可指定数据与产物根目录，后续验题也要指定同一路径。上面的复算和索引命令使用仓库默认目录。

## 单独下载数据

如需提前缓存原始六题的数据，在安装后运行 `edf fetch`。

原始六题共用三份原始数据，下载到 `data/raw/`，约 152 MB。数据来自 [荷兰 Loenen 排水工程](https://doi.org/10.4121/0562e37c-5af7-41d1-9679-61880878eb46.v1)、[多伦多教室光谱采光资料](https://doi.org/10.4121/88f4eefd-cac9-4a0d-8b04-2c0e471b4128.v1) 和 [Toronto CWEC 气象](https://energyplus-weather.s3.amazonaws.com/north_and_central_america_wmo_region_4/CAN/ON/CAN_ON_Toronto.716240_CWEC/CAN_ON_Toronto.716240_CWEC.epw)。直接运行 `edf build` 也会自动下载。

多地点实验另用 [瑞士住宅平面数据](https://huggingface.co/datasets/philippds/modified-swiss-dwellings-enriched)、[苏黎世气象数据](https://climate.onebuilding.org/WMO_Region_6_Europe/CHE_Switzerland/ZH_Zurich/CHE_ZH_Zurich.Affoltern.066640_TMYx.2009-2023.zip)、[SWMMCanada 管网](https://github.com/Zhonghao1995/SWMMCanada) 和 [Tuindorp 管网](https://data.4tu.nl/datasets/7408b922-3916-4cf2-9fad-afcbabb08bb4)。如需在构建前单独下载，可运行下面这条命令，文件会保存到 `data/batch/raw/`。

```bash
python -c "from pathlib import Path; from edf.batch.sources import fetch; fetch(Path.cwd(), 'light'); fetch(Path.cwd(), 'water')"
```

## 原始六题的验收目标

| 题面 | 决策 | 本次构建的验收目标 |
|---|---|---|
| [R1 暴雨溢流改造](docs/tasks.md#r1) | 在 1,887 个地点与设施组合里选最多 24 项 | 相对无改造减少至少 27% 合流溢流量 |
| [R2 修订初稿](docs/tasks.md#r2) | 原样保留初稿至少 18 项 | 相对初稿再减至少 7% |
| [R3 场地退出](docs/tasks.md#r3) | 6 个地点禁用，保留另 18 项并补选 | 相对无改造减少至少 23% |
| [D1 遮阳布置](docs/tasks.md#d1) | 选择安装面、排数与出挑 | 直晒点时减少至少 20%，保留至少 80% 的达标采光点时 |
| [D2 上午眩光](docs/tasks.md#d2) | 重做正面单板初稿 | 指定时刻和视点的 DGP ≤ 0.35，直晒不超过初稿，保留至少 80% 的达标采光点时 |
| [D3 净空变更](docs/tasks.md#d3) | 只能在侧窗安装，每排最多出挑 40 cm | 满足 D1 的两项目标 |

雨洪任务同时检查总面积、单个排口、地面溢水和期末管网存水。采光任务同时限制板面积，按 18 个桌面点每天 10 小时计算，一个测点在一个小时达到 300 lx 计一个达标点时。详细阈值、基准数据和限制见每题 task.json。出题算法、假设和适用范围见 [数据与验收说明](docs/protocol.md)。

## 验收结果与评测边界

| 输出 | 退出码 | 含义 |
|---|---:|---|
| PASS | 0 | 合法且达标，奖励 1 |
| FAIL | 1 | 方案违反限制或可靠复算未达标，奖励 0 |
| INVALID | 2 | 工程、版本、输入文件或模拟器异常，不计分 |
| UNVERIFIED | 3 | 证据不足、接近雨洪门槛或两档结论不一致，不计分 |

每次验收的 `receipt.json` 和模拟证据保存在 `build/runs/<ID>/<运行编号>/`。原始六题的原件、基线和出题对照分别保存在 `data/raw/`、`data/prepared/` 和 `data/controls/`。

评测时只提供单题目录。原始六题使用 `build/tasks/<ID>/`，扩展题使用 `edf export` 导出的目录。代码、示例、报告和 `private/` 目录留在评测端。划分数据时，将同一场地、管网或建筑图纸衍生的题目放在同一组，避免前序设计泄露到测试集。

当前实现假设评测端文件可信。对外部署仍需账户隔离、资源配额和访问控制。
