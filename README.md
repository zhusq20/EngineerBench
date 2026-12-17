# Engineering Data Factory

把两套真实工程资料转换成可独立验收的改造题。程序下载原件、核对 SHA-256、构建模型、计算对照、生成题面，再对提交的 JSON 方案重新跑物理模拟。已有工程的这条流程可以无人值守运行，不需要 API 密钥或逐题人工标分。

目前是**两处工程、六道关联开发题**。Loenen 管网和多伦多 DA 200 教室来自公开数据，预算、初稿、投诉和条件变更由程序构造。适合开发与回归测试，不能据此估算跨城市或跨建筑泛化。

## 下载数据

在仓库根目录运行以下命令（Python 3.10–3.12）。已安装项目时只需执行 `edf fetch`。

```bash
python -m pip install -e .
edf fetch
```

六道开发题共用三份原始数据，下载到 `data/raw/`，约 152 MB。数据来自 [荷兰 Loenen 排水工程](https://doi.org/10.4121/0562e37c-5af7-41d1-9679-61880878eb46.v1)、[多伦多教室光谱采光资料](https://doi.org/10.4121/88f4eefd-cac9-4a0d-8b04-2c0e471b4128.v1) 和 [Toronto CWEC 气象](https://energyplus-weather.s3.amazonaws.com/north_and_central_america_wmo_region_4/CAN/ON/CAN_ON_Toronto.716240_CWEC/CAN_ON_Toronto.716240_CWEC.epw)。直接运行 `edf build` 也会自动下载。

多地点实验另用 [瑞士住宅平面数据](https://huggingface.co/datasets/philippds/modified-swiss-dwellings-enriched)、[苏黎世气象数据](https://climate.onebuilding.org/WMO_Region_6_Europe/CHE_Switzerland/ZH_Zurich/CHE_ZH_Zurich.Affoltern.066640_TMYx.2009-2023.zip) 和 [SWMMCanada 管网](https://github.com/Zhonghao1995/SWMMCanada)。需要时另运行下面这条命令，文件会保存到 `data/batch/raw/`。

```bash
python -c "from pathlib import Path; from edf.batch.sources import fetch; fetch(Path.cwd(), 'light'); fetch(Path.cwd(), 'water')"
```

## 直接试用

在项目根目录执行。当前工作区已装好依赖并生成题包。换到新机器时请先按下一节安装。

```bash
source .venv/bin/activate
export OPENBLAS_NUM_THREADS=1 TMPDIR=/tmp
cat build/tasks/R1/TASK.md
edf verify R1 examples/rain.json
edf verify D1 examples/shade.json
```

可复制 examples 下的 JSON，修改后再次提交。只需提供方案，评测端独立构建模型并计算指标。程序打印判定和完整回执路径。修改方案时把文件放在题包目录外，题包中的每个文件都受校验保护。

## 在干净环境重建

已在 Linux x86-64 和 Python 3.10 验证。依赖由 [pyproject.toml](pyproject.toml) 管理，SWMM 及 Radiance 使用安装包所带的原生引擎。首轮需联网下载约 152 MB 工程及气象资料，另给场景转换和并行模拟预留约 5 GB 空间。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
export OPENBLAS_NUM_THREADS=1 TMPDIR=/tmp
edf build --jobs 3 --fresh
python scripts/replay.py --jobs 3
pytest -q
```

- `edf build --domain water` 或 `edf build --domain light` 仅构建一个领域。普通构建可复用已校验的出题对照。`--fresh` 会重新编译、重新模拟全部对照并覆盖相应开发题。请在构建结束后再验题。
- `edf --root /path/to/run build` 可另选数据与产物根目录。验证时也传入同一个 `--root`。配套回归脚本和集成测试使用本仓库下的默认目录。
- `pytest -q` 做快速检查，缺少题包时跳过对应的集成测试。`python scripts/replay.py --jobs 3` 对六题各重算一个可行解和一个合法反例，再对两份额外方案重算。查看[逐题复算结果](reports/replay.md)和[机器可读摘要](reports/replay.json)。测试还会从本机回执对应的原生文件复核指标。

## 六道开发题

| 题面 | 决策 | 本次构建的验收目标 |
|---|---|---|
| [R1 暴雨溢流改造](build/tasks/R1/TASK.md) | 在 1,887 个地点与设施组合里选最多 24 项 | 相对无改造减少至少 27% 合流溢流量 |
| [R2 修订初稿](build/tasks/R2/TASK.md) | 原样保留初稿至少 18 项 | 相对初稿再减至少 7% |
| [R3 场地退出](build/tasks/R3/TASK.md) | 6 个地点禁用，保留另 18 项并补选 | 相对无改造减少至少 23% |
| [D1 遮阳布置](build/tasks/D1/TASK.md) | 选择安装面、排数与出挑 | 直晒点时减少至少 20%，保留至少 80% 的达标采光点时 |
| [D2 上午眩光](build/tasks/D2/TASK.md) | 重做正面单板初稿 | 指定时刻和视点的 DGP ≤ 0.35，直晒不超过初稿，保留至少 80% 的达标采光点时 |
| [D3 净空变更](build/tasks/D3/TASK.md) | 只能在侧窗安装，每排最多出挑 40 cm | 满足 D1 的两项目标 |

雨洪任务同时检查总面积、单个排口、地面溢水和期末管网存水。采光任务同时限制板面积，按 18 个桌面点每天 10 小时计算，一个测点在一个小时达到 300 lx 计一个达标点时。详细阈值、基准数据和限制见每题 task.json。出题算法、假设和适用范围见 [数据与验收说明](docs/protocol.md)。

## 验收和文件边界

| 输出 | 退出码 | 含义 |
|---|---:|---|
| PASS | 0 | 合法且达标，奖励 1 |
| FAIL | 1 | 方案违反限制或可靠复算未达标，奖励 0 |
| INVALID | 2 | 工程、版本、输入文件或模拟器异常，不计分 |
| UNVERIFIED | 3 | 证据不足、接近雨洪门槛或两档结论不一致，不计分 |

- `data/raw/` 保存原件，`data/prepared/` 保存只读基线，`data/controls/` 保存出题对照和证据。
- **每次只向答题方提供一个 `build/tasks/<ID>/` 目录。** 内含 TASK.md、task.json 以及该题所需的管网和清单或几何、材料、测点和气象。变更题会公开前序设计，不应一次发放全部题或把同一工程切分到训练与测试两边。
- `build/private/` 保存对照、参考解、反例和校验记录。`build/runs/<ID>/<运行编号>/` 保存每次验收的 receipt.json 及原生证据。代码、examples、reports 和这些内部目录均留在评测端。重放记录的路径指向产生它的本地运行。
- 当前假设评测端文件可信。受限的 JSON 输入、独立进程和哈希检查用于限制提交范围及检测误改。对外部署仍需账户隔离、资源配额与访问控制。

数据和大型产物在本地保留，Git 忽略这些目录。模拟结论只适用于给定工程假设，未经现场校准与施工审查。
