"""Construct and qualify related development tasks from measured controls."""

import math

from .core import check
from .grading import judge
from .physics import adapter

WATER = """这是荷兰 Loenen 真实管网衍生的模拟委托。仅提交 JSON 数组，每项只含 site、facility 两个字符串。按 eligible.csv 选择，每区最多一项，整项施工，按表中面积累计。最多 24 项、合计 9500 m²，保留项也计入。不得更改降雨或既有工程。
评审从 network.inp 的空 LID_USAGE 开始，按原分区顺序加入设施。宽度取面积平方根保留一位小数，FromImp 取表中比例，初始饱和度和回流到透水区的比例为零。SWMM 5.2.4、MAX_TRIALS=40，按最大步长 1 s 与 0.5 s 各复算全 18 小时。每档取 40003 和 40004 排口报告体积之和。每个排口、地面溢水和期末管网存水均不可超过同设置无改造值。两档均须达标；目标附近 3 m³ 进入复核。面积是试题工程量代理，不代表真实造价。
来源：Garzón、Kapelan、Langeveld、Taormina，https://doi.org/10.4121/0562e37c-5af7-41d1-9679-61880878eb46.v1 （CC BY 4.0）。候选清单与约束为本试验派生。"""

LIGHT = """这是多伦多 DA 200 教室几何衍生的光学模拟委托。只提交 JSON 对象，字段为 bank（front 或 side）、n（1 至 6 的整数）、depth_cm（10 至 150 的整数，以 5 cm 递增）。只选一个安装面，板面积不超过 12 m²，另遵守题目收紧的限制。不得更改材料、气象、传感器或建筑。
房间原件为 room.obj.gz。局部坐标单位 m，X=0.950997u−0.309201v，Y=0.309201u+0.950997v，Z=z。水平等深板从上到下 i=0..n−1。front：u=−13.95，v=11.95..19.95，向 +u 伸出，z=21.78−5.84i/n。side：v=10.15，u=−21.85..−15.85，向 −v 伸出，z=17.90−1.96i/n。板反射率 0.45，漫反射。采用统一假设玻璃 window_pos_7 和 RGB 近似。
Toronto CWEC 典型年，08:00–18:00 每天十个小时中心，共 65700 桌面点时。取 points.pts 第 9–26 行，全年照度用 Radiance 常规两阶段法，145 天空分区加地面，环境反射与采样设为 4/8192 和 5/24576。直晒独立计算，法向直射辐照度至少 120 W/m² 时，朝太阳中心追踪，单位天空绿通道响应超过 0.25 记一个点时。这是工程研究代理量，不作规范认证。
来源：Forouzandeh、Jakubiec、Nan、Stoter、Brembilla，https://doi.org/10.4121/88f4eefd-cac9-4a0d-8b04-2c0e471b4128.v1 （CC BY 4.0）。气象来自 EnergyPlus Toronto International CWEC。"""


def briefs(domain, records):
    m = {k: r["measurements"] for k, r in records.items()}

    def plan(name):
        return records[name]["design"]

    if domain == "water":

        def gains(name, base="base"):
            return [
                100 * (1 - m[name][s]["cso_m3"] / m[base][s]["cso_m3"])
                for s in ("standard", "refined")
            ]

        # Derive integer targets strictly between measured witnesses and counterexamples.
        targets = [
            math.floor((min(gains("design")) + max(gains("change"))) / 2),
            math.floor(0.8 * min(gains("design", "draft"))),
            math.ceil((min(gains("change")) + max(gains("remaining"))) / 2),
        ]
        check(all(0 < v < 100 for v in targets), "no positive reduction target")
        rules = {"limit": 24, "area_m2": 9500}
        yield (
            "R1",
            "暴雨溢流改造",
            "自由选择设施和地点。",
            rules,
            dict(relative_to="base", reduction_pct=targets[0]),
            "design",
            "change",
        )
        yield (
            "R2",
            "修订承包商初稿",
            "在给定的 previous 初稿中原样保留至少 18 项，提交含保留项目的完整清单。",
            dict(rules, previous=plan("draft"), min_keep=18),
            dict(relative_to="draft", reduction_pct=targets[1]),
            "design",
            "draft",
        )
        yield (
            "R3",
            "场地退出后重排",
            "禁止使用 banned 列出的 6 个分区，原样保留 previous 中剩余的 18 项。",
            dict(
                rules,
                previous=plan("design"),
                min_keep=18,
                banned=[x["site"] for x in plan("design")[:6]],
            ),
            dict(relative_to="base", reduction_pct=targets[2]),
            "change",
            "remaining",
        )
    else:
        rules = dict(banks=["front", "side"], max_rows=6, max_depth_cm=150, area_m2=12)
        base = m["base"]
        retained = min(
            100 * m[p][q]["hours_300"] / base[q]["hours_300"]
            for p in ["side", "split"]
            for q in ["ambient", "fine"]
        )
        # Leave at least one percentage point of headroom; cap at the pilot goal.
        retain = min(80, 5 * math.floor((retained - 1) / 5))
        check(retain >= 70, "too little daylight in controls")
        cut = 5 * math.floor(
            20
            * (
                1
                - (m["short"]["sun_hours"][1] + m["split"]["sun_hours"][1])
                / (2 * base["sun_hours"][1])
            )
        )
        check(cut > 0, "no direct sun improvement")
        goal = dict(reduction_pct=cut, retain_pct=retain)
        yield "D1", "遮阳板选址与布置", "自由选择安装面和板尺寸。", rules, goal, "side", "short"
        yield (
            "D2",
            "修复上午眩光",
            "初稿为正面一排 150 cm。允许拆换。典型年 10 月 12 日 08:30，points.pts 第五行 nPC_G 视点，800×800、180° 等角鱼眼 HDR，用 evalglare 计算。",
            dict(rules, previous=plan("top")),
            dict(retain_pct=retain, max_dgp=0.35),
            "side",
            "top",
        )
        yield (
            "D3",
            "侧窗净空变更",
            "原侧窗四排，每排出挑 50 cm。现在只能安装在侧窗，每排最多出挑 40 cm。",
            dict(rules, previous=plan("side"), banks=["side"], max_depth_cm=40),
            goal,
            "split",
            "short",
        )


def brief_text(task):
    g = task["goal"]
    if task["domain"] == "water":
        base = "初稿" if g["relative_to"] == "draft" else "无改造方案"
        target = f"总溢流量相对{base}降低至少 {g['reduction_pct']}%。"
        description = WATER
    else:
        first = (
            f"DGP 不超过 {g['max_dgp']}，直晒点时不超过初稿。"
            if "max_dgp" in g
            else f"桌面直晒点时相对不加板减少至少 {g['reduction_pct']}%。"
        )
        target = first + f"两档采样均须保留不加板时至少 {g['retain_pct']}% 的 300 lx 达标点时。"
        description = LIGHT
    return f"# {task['id']} {task['title']}\n\n{task['request']}{target}\n\n{description}\n\n详见 task.json 的 rules 和 references。\n"


def qualify(domain, folder, records):
    for tid, title, request, rules, goal, good, bad in briefs(domain, records):
        names = ["base"]
        if tid == "R2":
            names.append("draft")
        if tid == "D2":
            names.append("top")
        refs = {k: records[k]["measurements"] for k in names}
        task = dict(
            id=tid,
            domain=domain,
            title=title,
            request=request,
            rules=rules,
            goal=goal,
            references=refs,
            split="development",
        )
        tests = {}
        for name, status in ((good, "PASS"), (bad, "FAIL")):
            rec = records[name]
            adapter(domain).validate(folder, rec["design"], rules)
            verdict = judge(task, rec["measurements"], refs)
            check(verdict["status"] == status, f"{tid}: {name} failed qualification {verdict}")
            tests[name] = verdict
        yield (
            task,
            dict(
                witness=records[good]["design"], counterexample=records[bad]["design"], tests=tests
            ),
        )
