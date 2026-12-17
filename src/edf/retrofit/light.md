# 八间房的联合遮阳改造

业主希望优先缓解直晒，同时保留每间房的自然采光。八扇窗共用一个安装预算。对每扇窗从 task.json 的 options 中选一个代码，不改的窗也填 `none`。提交与 blank.json 同形的 JSON 对象。只允许列出的产品，费用合计不超过 budget。可在自己的模型中试算。

## 建模范围与单位

八间房来自同一张瑞士住宅楼层图。每间房用一个独立矩形近似，室内净尺寸、窗位、窗高和轴向见 rooms 的 geometry。没有模拟房间间的反射、相邻建筑、家具或多层投影。假设图纸正 Y 为北，统一使用题包内的苏黎世典型年。按同一楼层的八间房汇总，不能把它们当作同一套住宅。该模型用于设计比较，未校准到实际楼栋。直晒指标不表示眩光概率。

单位为米。W1.rad 至 W8.rad 分开运行，各自的 .xyz 是世界坐标系中九个工作面点，法向朝上。局部 x 轴方向为 (axis_x, axis_y)，局部 y 轴为 (−axis_y, axis_x)，室内为正 y。窗在 y=0，横向从 left 至 right，高度从 sill 至 head。遮阳板向负 y 出挑。板材用 Radiance 的不透明 plastic，RGB 反射率均为 0.35，镜面反射和粗糙度均为 0。

- H 为覆盖整窗宽的窗顶水平板。B 为三排等宽水平板，局部高度分别为 head、head − 窗高 / 3、head − 2 × 窗高 / 3。
- L 和 R 为单片竖直侧翼，覆盖整窗高，分别固定于 left、right。代码中的数字为每片的出挑厘米数。
- cost 是约定的施工成本单位。每扇改造窗按 35 加每片 16 加每平方米 100 计算并向上取整。面积 area 以 m² 计，保留五位小数。实际结算以 options 数值为准。

## 物理验收

按当地标准时每天 08–18 时各小时的中点计算。一个测点在一个小时满足条件，记一个测点小时。baseline 给出各窗无板时的原始测量值。

1. 对太阳在地平线上方且法向直射辐照度至少 120 W/m² 的小时，从工作面点向太阳中心作射线。穿过窗孔且未被板挡住计直晒。再用 Radiance rtrace 的直透射结果核对，透射绿通道阈值为 0.02。每间房全年射线分歧总数记为 beam_error，超过 3 且超过该房直晒总量的 0.5% 时暂不计分。为给判定留余量，上午和下午的解析直晒数各加一次本房 beam_error。分别合计八间房的结果，不得超过 targets.am 和 targets.pm。13 时为分界。
2. 使用 gendaymtx 默认天空划分、rfluxmtx 固定采样序列，在两档反射次数和环境采样数（3 / 3072、4 / 6144）下计算全年逐小时照度。每间房每档分别统计达到 300 lx 的测点小时，再除以同档 baseline.regular 或 baseline.fine。各房的百分比须达到 retain_pct 所列下限。卧室为 92%，起居和餐饮空间为 94%。
3. 两档都高出下限至少 0.5 个百分点才确认该房采光达标，两档都低于下限至少 0.5 个百分点才确认未达标。其余情况返回 UNVERIFIED，不能当作失败。入选的每个产品还在两档更高采样下事先核查过。所有房间的采光及两个时段的直晒均须合格。

## 资料

图纸出自 Standfest 等的 [Swiss Dwellings](https://doi.org/10.5281/zenodo.7788422)，经 van Engelenburg 等的 [Modified Swiss Dwellings](https://data.4tu.nl/datasets/e1d89cb5-6872-48fc-be63-aadd687ee6f9) 和 [PhilippDS 的几何表](https://huggingface.co/datasets/philippds/modified-swiss-dwellings-enriched) 获取。按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 署名，已筛选、近似并重建。原始轮廓与标识见 rooms 下的 source。气象来自 [Climate.OneBuilding](https://climate.onebuilding.org/)，具体文件和摘要见 sources.json。
