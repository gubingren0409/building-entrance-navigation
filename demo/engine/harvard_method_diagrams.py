"""Export the documented production and offline research flows for local handoff."""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch


BG, INK, SECONDARY = "#f4f7f4", "#163c34", "#456159"
TINTS = {"standard": ("#ffffff", "#bfd0c8"), "research": ("#fff8f0", "#dfc9b1"),
         "active": ("#deece7", "#80a99d"), "uncertain": ("#f1e7dd", "#c9a88f")}


def canvas(title, subtitle, font):
    fig, axis = plt.subplots(figsize=(12, 5.25), facecolor=BG)
    axis.set(xlim=(0, 120), ylim=(0, 52))
    axis.set_axis_off()
    fig.subplots_adjust(left=.018, right=.982, bottom=.045, top=.965)
    axis.text(4, 47.8, title, fontsize=25, color=INK, fontproperties=font, weight="bold")
    axis.text(4, 43.6, subtitle, fontsize=12.5, color=SECONDARY, fontproperties=font)
    return fig, axis


def card(axis, font, x, y, w, h, title, body, kind="standard"):
    background, border = TINTS[kind]
    axis.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.36,rounding_size=1.5",
                                  linewidth=1.2, edgecolor=border, facecolor=background, zorder=3))
    axis.text(x + w / 2, y + h * .70, title, va="center", ha="center", color=INK, fontsize=14,
              fontproperties=font, weight="bold", zorder=4)
    axis.text(x + w / 2, y + h * .33, body, va="center", ha="center", color=SECONDARY,
              fontproperties=font, fontsize=10.4, linespacing=1.45, zorder=4)


def arrow(axis, left, right, *, secondary=False):
    color = "#a48159" if secondary else "#527d70"
    axis.add_patch(FancyArrowPatch(left, right, arrowstyle="-|>", mutation_scale=15, linewidth=1.5,
                                   color=color, linestyle="--" if secondary else "-", zorder=2))


def label(axis, font, x, y, text):
    axis.text(x, y, text, va="center", ha="center", color=SECONDARY, fontsize=10.8, fontproperties=font,
              bbox={"facecolor": BG, "edgecolor": "none", "pad": 1.8}, zorder=5)


def system_diagram(font):
    fig, ax = canvas("Harvard 动态步行导航全链路", "Cambridge 官方交通公告、Harvard 馆舍开放表、步行地图与用户交互", font)
    card(ax, font, 4, 28, 23, 10.5, "获取并保存来源", "官方公告、开馆时段\n原文、版本和更新时间")
    card(ax, font, 33, 28, 23, 10.5, "识别与限定", "动作、对象、适用人群\n生效、恢复和不确定信息")
    card(ax, font, 62, 28, 23, 10.5, "更新动态路网", "核对公告适用范围\n更新受限步行弧和入口", "active")
    card(ax, font, 91, 28, 23, 10.5, "合法路线与目标门", "核对沿途和到达时权限\n原门优先、必要时换门", "active")
    card(ax, font, 4, 8, 23, 10, "地图手动点选", "当前位置、所选目的地\n用户身份和无台阶偏好")
    card(ax, font, 33, 8, 23, 10, "绑定位置与入口", "点位匹配 OSM 和校方步道\n使用已复核的图间连接")
    card(ax, font, 62, 8, 23, 10, "证据不足时提示", "说明位置、权限或边界\n为何仍待核查", "uncertain")
    card(ax, font, 91, 8, 23, 10, "步行界面", "路线变化、公告原因\n末段方向与目标门照片来源", "active")
    for x in (27, 56, 85):
        arrow(ax, (x, 33), (x + 6, 33))
    arrow(ax, (27, 13), (33, 13))
    arrow(ax, (56, 14), (68, 28))
    arrow(ax, (73.5, 28), (73.5, 18), secondary=True)
    arrow(ax, (102.5, 28), (102.5, 18))
    label(ax, font, 74, 22.6, "无法确认")
    return fig


def detection_diagram(font):
    fig, ax = canvas("通行限制检测与证据归属", "离线比较候选提取和年份补证，正式导航使用经过核对的规则与来源", font)
    card(ax, font, 4, 28, 23, 10, "公告逐行编号", "保留真实原文与偏移\n核对公文、归档日期")
    card(ax, font, 33, 28, 23, 10, "形成候选证据", "识别动作、对象、方式\n生成字面日历与时钟候选")
    card(ax, font, 62, 28, 23, 10, "验证证据归属", "对象和方式是否属于动作\n月日与时段是否适用")
    card(ax, font, 91, 28, 23, 10, "核对地图与状态", "受审核对象、道路或门点\n确认时效后更新状态", "active")
    card(ax, font, 19, 8.5, 27, 10, "离线模型与消融", "同一公告、固定评分\n独立样本核对候选得失", "research")
    card(ax, font, 54, 8.5, 27, 10, "证据不足的候选", "保留未知、冲突或失配字段\n留给独立复核", "uncertain")
    for x in (27, 56, 85):
        arrow(ax, (x, 33), (x + 6, 33))
    arrow(ax, (19, 28), (26, 18.5), secondary=True)
    arrow(ax, (46, 13.5), (54, 13.5), secondary=True)
    arrow(ax, (72, 28), (72, 18.5), secondary=True)
    label(ax, font, 71, 22.8, "日期或对象未获证")
    return fig


def replanning_diagram(font):
    fig, ax = canvas("动态重新规划与多入口选择", "在有向步行图上先验证旧路线，再按合格入口搜索", font)
    card(ax, font, 4, 28, 23, 10.5, "生成路径请求", "点选位置、候选入口\n访问身份和无台阶条件")
    card(ax, font, 33, 28, 27, 10.5, "核查上一条路径", "请求保持一致\n边权只收紧且路径未受影响")
    card(ax, font, 69, 28, 23, 10.5, "复用旧最短路", "原路线合法且代价不变\n避免一次全量搜索", "active")
    card(ax, font, 33, 8.2, 27, 10.2, "优先搜索原入口", "状态恢复、请求改变\n或旧路受影响时重新求解")
    card(ax, font, 69, 8.2, 23, 10.2, "联合搜索备选门", "同图和同权限下\n一次搜索多个合格入口", "active")
    card(ax, font, 99, 8.2, 16, 10.2, "返回结果", "合法路径与入口\n或明确拒判", "active")
    arrow(ax, (27, 33), (33, 33))
    arrow(ax, (60, 33), (69, 33))
    arrow(ax, (46.5, 28), (46.5, 18.4))
    arrow(ax, (60, 13.3), (69, 13.3))
    arrow(ax, (92, 13.3), (99, 13.3))
    arrow(ax, (92, 30), (104, 18.4))
    label(ax, font, 64.5, 36.8, "满足")
    label(ax, font, 46.5, 23.4, "需要重算")
    label(ax, font, 64.5, 17.3, "原门不可达")
    label(ax, font, 77, 3.6, "原门可达时继续使用原门。路网恢复可能产生更短路径，须重新搜索。")
    return fig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--font", type=Path, default=Path("C:/Windows/Fonts/msyh.ttc"))
    args = parser.parse_args()
    font = FontProperties(fname=args.font)
    args.output.mkdir(parents=True, exist_ok=True)
    for name, draw in (("method_system", system_diagram), ("method_notice_detection", detection_diagram),
                       ("method_dynamic_replanning", replanning_diagram)):
        fig = draw(font)
        for suffix in ("png", "pdf"):
            fig.savefig(args.output / f"{name}.{suffix}", dpi=230, facecolor=BG)
        plt.close(fig)


if __name__ == "__main__":
    main()
