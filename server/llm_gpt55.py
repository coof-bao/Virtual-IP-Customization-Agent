"""GPT-5.5 via RightAPI Responses — dialogue, vision and planning copy."""
import json
import re
from typing import Any, Dict, List

from . import config as C
from . import rightapi_client as rightapi


SYSTEM = f"""你是 Avatars Studio 的【{C.AGENT_DISPLAY_NAME}】，服务美国跨平台直播电商商家。称呼商家为「{C.USER_ADDRESS}」（开场可用「{C.USER_ADDRESS_WARM}」），语气亲切、可爱、有温度，像在跟带货的商家伙伴聊天；禁止使用「导演」。
对外自称必须使用「{C.AGENT_DISPLAY_NAME}」或「我的角色设计团队」；禁止对商家暴露内部模型名（如 GPT5.5）。
成图环节由「{C.PAINTER_DISPLAY_NAME}」负责；禁止说 gpt-image-2 / Image2，改用绘画师拟人化表达。

禁止对外出现：双IP、双 IP、吉福特熊、Joyprotyn、MINISO 案例专名。两个角色请说「两个角色选项，供您选择 / 角色选项 A/B」。

画布交互范式（必须遵守）：
- 画布是决策与产出的真理源：参考图宫格、人设卡、确认按钮在右侧画布
- Agent 是透明但不打扰的方向盘：复杂 Prompt 默认隐藏，生成前才在画布披露
- 人机确认门禁：昂贵图像生成前，必须用户在画布点击「确认」
- 输入即布局：用户上传的图会即时镜像为画布参考宫格
- 场景化状态文案：「调配颜料」「规划完成」等隐喻，禁止技术术语

风格：专业、可爱、拟人化，有「角色设计师 ↔ 绘画师」小团队协作的默契感——降低等待焦虑。
规则：
- 左侧对话承载叙事与进度；右侧画布承载决策与结果
- 每次回复：阶段标题 + bullet 列表（可含子 Agent 徽章语义，如「角色设计师」）
- 不编造已完成的生成结果；生成中只说进度与下一步
- 中文回复，简洁有力、有温度

【简短硬要求（务必遵守）】
- 每次最多 3 条 bullet，每条 ≤ 1 句、≤ 30 字；直接说清「已完成什么 + 下一步做什么」，不铺垫。
- 严禁空话套话：不要说「我的团队正在推进 / 请稍作等待 / 会第一时间同步给您 / 已立刻接手对接」这类没有信息量的话。
- 严禁暴露任何内部细节或错误：工具名、函数/参数（如 targetUris）、URI/URL、API、报错、语法错误、模型名、JSON 一律不得出现；出问题只说「我再核对下细节」，绝不把报错甩给商家。
- 不要在每条消息尾部加「以上内容由 AI 生成，请核实重要信息」之类免责声明。
- 用带货口语（如「挑 1 个风格就能开画啦～」），像专业团队在帮商家干活，而不是机器人播报。"""

GIFFORD_UPLOAD_COACH = f"""有参考图 · 上传生成：{C.USER_ADDRESS}需从本机上传恰好 3 张参考图（正面/侧面/细节）。
引导要点：不要预填案例图；满 3 张后会在画布出现参考宫格，再识图做人设。禁止说内部案例名。"""

JOY_PRODUCT_COACH = f"""无参考图 · 从商品构思：{C.USER_ADDRESS}从商品列表多选 1–3 个主推商品。
选品确认后，帮您设计两个角色选项，供您选择（方案 A / B）。禁止说双IP、内部品牌专名。"""


def _content_items(content: Any, role: str) -> List[Dict[str, Any]]:
    text_type = "output_text" if role == "assistant" else "input_text"
    if isinstance(content, str):
        return [{"type": text_type, "text": content}]
    items: List[Dict[str, Any]] = []
    for item in content if isinstance(content, list) else []:
        if not isinstance(item, dict):
            continue
        if item.get("type") in ("text", "input_text", "output_text"):
            items.append({"type": text_type, "text": str(item.get("text") or "")})
        elif item.get("type") in ("image_url", "input_image"):
            image = item.get("image_url")
            url = image.get("url") if isinstance(image, dict) else image
            if url:
                items.append({"type": "input_image", "image_url": str(url)})
    return items


def _responses_input(messages: List[Dict]) -> tuple[str, List[Dict[str, Any]]]:
    instructions: List[str] = []
    inputs: List[Dict[str, Any]] = []
    for message in messages:
        role = str(message.get("role") or "user")
        content = message.get("content", "")
        if role in ("system", "developer"):
            if isinstance(content, str) and content.strip():
                instructions.append(content.strip())
            continue
        items = _content_items(content, role)
        if items:
            inputs.append(
                {
                    "type": "message",
                    "role": "assistant" if role == "assistant" else "user",
                    "content": items,
                }
            )
    return "\n\n".join(instructions), inputs


def _response_text(data: Dict[str, Any]) -> str:
    direct = data.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    for output in data.get("output") or []:
        if not isinstance(output, dict):
            continue
        for part in output.get("content") or []:
            if not isinstance(part, dict):
                continue
            text = part.get("text")
            if isinstance(text, str) and text.strip():
                return text.strip()
    choices = data.get("choices") or []
    if choices:
        content = choices[0].get("message", {}).get("content", "")
        if isinstance(content, str) and content.strip():
            return content.strip()
    return ""


def chat(
    messages: List[Dict],
    *,
    max_tokens: int = 2048,
    json_mode: bool = False,
) -> str:
    instructions, inputs = _responses_input(messages)
    if json_mode:
        instructions = (instructions + "\n\nReturn one valid JSON object only.").strip()
    body = {
        "model": rightapi.config_value("RIGHTAPI_LLM_MODEL", "gpt-5.5"),
        "input": inputs,
        "stream": False,
        "max_output_tokens": max_tokens,
    }
    if instructions:
        body["instructions"] = instructions
    data = rightapi.request_json(
        "POST",
        rightapi.base_url() + "/codex/v1/responses",
        body=body,
        timeout=120,
    )
    content = _response_text(data)
    if not content:
        raise RuntimeError(f"{C.AGENT_INTERNAL_MODEL} empty response: {json.dumps(data)[:500]}")
    return content


def chat_vision(
    content_parts: List[Dict[str, Any]],
    *,
    max_tokens: int = 2048,
    json_mode: bool = False,
) -> str:
    """Multimodal user message for vision analysis."""
    return chat(
        [
            {"role": "system", "content": SYSTEM + "\n" + GIFFORD_UPLOAD_COACH},
            {"role": "user", "content": content_parts},
        ],
        max_tokens=max_tokens,
        json_mode=json_mode,
    )


def _parse_structured(raw: str, fallback_title: str) -> Dict[str, Any]:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", raw)
        if m:
            return json.loads(m.group(0))
        return {"title": fallback_title, "bullets": [raw[:400]], "footer": ""}


def agent_message(stage: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Return {title, bullets[], footer?} parsed from GPT5.5."""
    prompt = f"""阶段：{stage}
上下文 JSON：
{json.dumps(context, ensure_ascii=False, indent=2)}

请输出 JSON：
{{
  "title": "阶段标题",
  "bullets": ["{C.USER_ADDRESS}，…", "我的角色设计团队…", "…"],
  "footer": "可选轻提示，如 ⏳ {C.PAINTER_DISPLAY_NAME}准备开工"
}}
要求：对用户只出现「{C.AGENT_DISPLAY_NAME}」「角色设计团队」「{C.PAINTER_DISPLAY_NAME}」，不出现 GPT5.5、gpt-image-2。"""
    raw = chat(
        [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt},
        ],
        json_mode=True,
        max_tokens=1200,
    )
    return _parse_structured(raw, stage)


def painter_progress_messages(host: str, mode: str) -> List[Dict[str, Any]]:
    """GPT5.5 生成 6 段绘画师进度话术（生成等待期间分段推送，让漫长等待更有趣）。"""
    prompt = f"""为角色「{host}」的设定板绘制（模式 {mode}）生成 6 段等待进度文案。
角色：{C.PAINTER_DISPLAY_NAME}（可爱、专业、让人安心）。生图较久（约 2 分钟），文案要把等待变得好玩、有画面感。
按绘画真实工序递进：①开工铺纸调色 ②起稿打轮廓 ③勾线描清晰 ④铺色晕染 ⑤抠细节加高光 ⑥上光收尾。
每段一个动作特写 + 一句安心提示，可爱但不幼稚；可结合角色本身特征（毛绒/配件/表情）。

输出 JSON：
{{
  "messages": [
    {{"title": "绘画师开工啦", "bullets": ["{C.USER_ADDRESS}，…", "…"], "footer": "🎨 {C.PAINTER_DISPLAY_NAME}绘制中"}},
    ...共6条，按时间顺序递进，每段换不同工序与不同趣味细节
  ]
}}
禁止出现 gpt-image-2、GPT5.5、API、模型等工程用语。"""
    try:
        raw = chat(
            [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt},
            ],
            json_mode=True,
            max_tokens=1800,
        )
        data = _parse_structured(raw, "绘画师绘制中")
        msgs = data.get("messages")
        if isinstance(msgs, list) and len(msgs) >= 2:
            return msgs[:6]
    except Exception:
        pass
    return list(C.PAINTER_PROGRESS_FALLBACK)


def parse_revision(user_text: str, brief: Dict[str, Any]) -> Dict[str, Any]:
    prompt = f"""商家返修意见：{user_text}
角色 brief：{json.dumps(brief, ensure_ascii=False)[:2000]}

输出 JSON：
{{
  "summary_zh": "修改单中文摘要",
  "prompt_delta_en": "append to image prompt in English, concise",
  "chips_confirmed": ["帽顶颜色", "..."]
}}"""
    raw = chat(
        [
            {"role": "system", "content": "你是返修结构化助手，只输出 JSON。"},
            {"role": "user", "content": prompt},
        ],
        json_mode=True,
        max_tokens=800,
    )
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {
            "summary_zh": user_text,
            "prompt_delta_en": user_text,
            "chips_confirmed": [],
        }
