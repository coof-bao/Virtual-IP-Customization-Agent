"""Painter progress copy — fun, segmented, no model names."""
import random
from typing import Dict, List, Tuple

from . import config as C

PHASES: List[Tuple[str, int, int, List[str]]] = [
    (
        "open_studio",
        0,
        14,
        [
            "打开颜料盒，今天先铺一层暖色调～",
            "把画架支好，竖版 9:16 构图先钉在心里。",
            "挑几支软毛刷——毛绒质感全靠它们。",
            "泡了杯茶，绘画师搓搓手，准备开工啦。",
            "把您的角色设定贴在画架旁，边看边画。",
        ],
    ),
    (
        "sketch",
        14,
        34,
        [
            "先起铅笔稿，把整体轮廓稳稳框住。",
            "头身比例先量一遍，胖乎乎最讨喜。",
            "帽顶、耳朵、轮廓的弧线正在对齐。",
            "眼睛的位置找准了，表情就有灵魂啦。",
            "橡皮擦轻轻修一下，线条更干净。",
        ],
    ),
    (
        "line",
        34,
        52,
        [
            "开始勾线，一笔一笔把轮廓描清晰。",
            "五官描细了，越看越有角色的样子。",
            "配件、小道具的线稿也在同步跟进。",
            "勾线笔换细的了，边缘更利落。",
        ],
    ),
    (
        "color",
        52,
        72,
        [
            "上色中——毛茸茸的质感一点点浮现。",
            "主色铺好，正在调它专属的那抹颜色。",
            "暖光打一层，直播间镜头里会很上镜。",
            "对照您选的风格配色，细节不跑偏。",
            "腮红点一点，可爱值直接拉满～",
        ],
    ),
    (
        "detail",
        72,
        88,
        [
            "抠细节啦：缝线、徽章、小配件逐个收拾。",
            "毛发一缕缕加高光，蓬松感出来了。",
            "手势区留白，方便以后做贴纸和挂件。",
            "表情矩阵一格格对齐，喜怒都要到位。",
            "再核一遍 9:16 安全边距，别切到脑袋。",
        ],
    ),
    (
        "varnish",
        88,
        100,
        [
            "铺最后一层光泽，画面透亮起来～",
            "晾干中……再眨一下眼就好。",
            "细节复查最后一遍，力求一次到位。",
            f"设定板马上好，请{C.USER_ADDRESS}准备对照验收。",
        ],
    ),
]


def phase_for_progress(progress: int) -> str:
    for name, lo, hi, _ in PHASES:
        if lo <= progress < hi:
            return name
    return "varnish"


def line_for_progress(progress: int) -> str:
    for _name, lo, hi, lines in PHASES:
        if lo <= progress < hi:
            return random.choice(lines)
    return random.choice(PHASES[-1][3])


_PHASE_TITLES = {
    "open_studio": ["绘画师开工啦", "颜料盒打开咯", "铺纸支画架"],
    "sketch": ["起稿打轮廓", "铅笔稿阶段", "先把比例框住"],
    "line": ["正在紧密勾线", "描线更清晰", "轮廓收拾中"],
    "color": ["铺色与晕染", "上色进行中", "调专属配色"],
    "detail": ["抠细节中", "加高光与质感", "配件精修"],
    "varnish": ["最后微调", "上光收尾", "马上揭晓"],
}

_TAILS = [
    "对照您的设定，一笔一笔来。",
    "稳稳的，好东西值得等一下下～",
    "绘画师全程盯着您的角色锚点画。",
    "再稍等片刻，成图很快端上来。",
    "细节都在照顾到，请放心等。",
]


def structured_message(progress: int, painter_name: str) -> Dict:
    line = line_for_progress(progress)
    phase = phase_for_progress(progress)
    title = random.choice(_PHASE_TITLES.get(phase, [f"{painter_name}绘制中"]))
    return {
        "title": title,
        "bullets": [f"{C.USER_ADDRESS}，{line}", random.choice(_TAILS)],
        "footer": f"🎨 {painter_name}绘制中",
    }
