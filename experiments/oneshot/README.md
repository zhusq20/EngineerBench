# 单次提交评测

每个模型对每个项目只能交一份最终 JSON。收卷程序没有评分步骤。评测程序从文件读取原始答案，无模型连接。提交失败、成本超限或物理不达标均不触发第二次作答。

## 本次设置

- 使用 [100 道联合改造题](../../benchmarks/retrofit100/tasks.jsonl)。在每个领域内按固定种子和题号的 SHA-256 值排序，先取 4 道雨洪和 16 道采光。顺序由 [ordered_ids](collect.py) 生成，选择过程只读领域和题号。固定种子为 `EngineerBench-retrofit100-oneshot-v1`。看到这 20 题的结果后，又测试了剩余 15 道雨洪题。全量雨洪按 19 道独立场地计，包含首批的 4 道。保留首批成绩，不把追加的 15 题混入首批分母。题目此前用于开发和调试。
- 三个模型收到相同的英文项目摘要和答题要求，见 [direct 提示](../agents100/protocol.py)。摘要包括位置、产品、价格、用地、基准值、几何或水力参数、工程要求和判定门槛。未提供完整逐时气象、原生工程文件、示例答案、单项模拟响应或历史成绩。
- Astra 通过 Codex CLI 0.177.4 的本地 stdio 接口作答。每题启用空目录和独立临时会话，关闭项目说明、环境访问、外部工具与搜索，要求只返回 JSON。收卷时核对客户端返回的模型和推理设置，拒绝模型切换、工具活动、非单轮或多份终稿。每个版本的推理强度均为 medium。使用客户端默认的生成长度设置。
- Qwen3.6-35B-A3B Q8_0 使用 [已归档的直接回答](../agents100/DESIGN_zh.md)，关闭额外思考，按最高概率生成。逐题核对三组提示的 SHA-256 值。模型客户端、默认系统上下文和推理预算有差别。历史 Python 初稿曾被告知可再修改四次，故未计入。
- 每份最终文本直接交给与 `edf verify` 相同的验收入口，不提取代码块、不补全、不选取多个候选中的一个。空答案与格式错误记作 FORMAT，超预算或用地记作 BUDGET，仿真未达标记作 FAIL，全部达标记作 PASS。UNVERIFIED 单列且剔除出可判定分母。INVALID 中止复算，保留答卷排查评测端。技术中断只留发题记录，不会自动重新发题或计成模型失败。

## 复算已有答卷

在仓库根目录按主 README 安装环境。无需模型账户、GPU 或 Harbor。缺少苏黎世气象压缩包时，验收器会联网下载并核对摘要。

```bash
export OPENBLAS_NUM_THREADS=1
python experiments/oneshot/score.py --answers reports/oneshot/answers.jsonl \
    --dest build/oneshot-replay --jobs 8
cmp reports/oneshot/projects.csv build/oneshot-replay/projects.csv
cmp reports/oneshot/summary.json build/oneshot-replay/summary.json
```

输出目录须为新目录。统计文件中 `pilot20` 为首批 20 题，`additional_water` 为追加 15 题，`water` 和 `light` 分别为已测的 19 道雨洪和 16 道采光。每份评测回执和原始模拟证据在 `evidence.zip` 中，目录编号为答案文件内从零开始的行号。文件修改时间和压缩包字节可能变化。逐题 CSV 的 `gap_pct` 表示偏离门槛最严重的指标的相对差距，计算沿用[原分析函数](../agents100/analyze.py)。它只辅助解释，二元验收标准不变。

## 启动独立的新实验

下列命令会使用本机已登录客户端的推理额度。已发出过的题会被跳过，包括已发题但尚未取得终稿的情况。同一目录扩展到更多题时使用相同参数并提高 `--limit`。不得因答案质量改用新目录重答。每个模型在每个目录的 `protocol.json` 固定了程序、提示、题库摘要和完整题号顺序。要只跑首批 20 题，可略去两个 `water.py` 命令和下方的 `--complete-water` 参数。

```bash
export OPENBLAS_NUM_THREADS=1
python experiments/oneshot/collect.py --model gpt-6.3-astra --effort medium \
    --limit 20 --out build/sample/astra63
python experiments/oneshot/collect.py --model gpt-6.2-astra --effort medium \
    --limit 20 --out build/sample/astra62
python experiments/oneshot/water.py --run build/sample/astra63
python experiments/oneshot/water.py --run build/sample/astra62
```

将新答卷与原始 Qwen 对照合并，并在独立临时目录验收。仅此合并步骤需要本地的 Qwen 归档包 `build/agents100/EngineerBench-Agents-evaluator.zip`，可用 `--baseline` 指定其他位置。该包不随公开仓库分发。复算本次已保存的答卷只需上一节的命令。

```bash
python experiments/oneshot/score.py --runs build/sample/astra63 build/sample/astra62 \
    --answers build/sample/answers.jsonl --limit 20 --complete-water --dest build/sample/graded
```
