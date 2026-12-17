# 住宅遮阳验收规则

原始几何来自 Standfest 等的 [Swiss Dwellings](https://doi.org/10.5281/zenodo.7788422)、van Engelenburg 等的 [Modified Swiss Dwellings](https://data.4tu.nl/datasets/e1d89cb5-6872-48fc-be63-aadd687ee6f9) 及 [PhilippDS 的 enriched 几何表](https://huggingface.co/datasets/philippds/modified-swiss-dwellings-enriched)。几何表按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 署名，已进行筛选、矩形近似和重建。保留场地、楼、楼层、房间编号和原始 WKT。气象采用 [Climate.OneBuilding 的 Zurich Affoltern 066640 TMYx 2009–2023](https://climate.onebuilding.org/WMO_Region_6_Europe/CHE_Switzerland/index.html)。下载地址及摘要见 sources.json。

房间取与窗平行的外接矩形，原始面积至少占矩形的 97%。忽略家具、墙厚、其他房间、邻楼和外部地形。图纸正 Y 方向假设为北，统一使用同一气象站。所有长度默认以米计。局部坐标以有窗墙面左端为原点，室内为 y 正向。局部 x 轴在世界平面为 (axis_x, axis_y)，局部 y 轴为 (−axis_y, axis_x)。玻璃由 room.rad 定义，所有板均为不透明漫反射塑料，RGB 反射率均为 0.35。板从 y=0 伸向 y 负向。top 水平板覆盖 [left, right]，从 head 起按 (head−sill)/count 的间距向下布置。left、right 竖板覆盖 [sill, head]，分别位于窗的 x 最小值和最大值。

按 rules.edges 选择一种安装方式。count 必须为 min_count 至 max_count 间的整数，depth_cm 为 5 至 max_depth_cm 间 5 的倍数。板总面积不能超过 max_area_m2。提交 JSON 对象，只含 edge、count、depth_cm。

1. 直晒。每天按本地标准时 08:00–18:00 的小时中心统计，am 指 13:00 前，pm 指 13:00 起，sun 覆盖全天使用时段。太阳在地平线上且法向直射辐照度至少 120 W/m² 时，从 sensors.xyz 的每个工作面点追向太阳中心，穿过窗孔且未被板遮挡计一个测点小时。相对无板基准，goal.metric 必须减少至少 goal.reduction_pct%。用 Radiance rtrace 的透射射线交叉核对。差异大于 3 个点时且超过直晒量的 0.5%，或达标余量不超过两份射线误差之和，暂不计分。
2. 采光。九个向上测点，全年使用时段共 32,850 测点小时。Radiance gendaymtx 默认 145 天空分区加地面，rfluxmtx 固定采样序列，反射与采样分别为 2/768 和 3/2048。全年达到 300 lx 的测点小时必须在两档中均保留相应无板基准的 goal.retain_pct%。两档结论不同则暂不计分。

这些是设计研究指标。直晒不等同于眩光概率，本题不判断结构、能耗、当地日照规范或现场施工可行性。
