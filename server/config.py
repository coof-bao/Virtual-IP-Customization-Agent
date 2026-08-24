import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("AVATARS_DATA_DIR", ROOT / "data")).expanduser().resolve()
SESSIONS_DIR = ROOT / "sessions"
ASSETS_DIR = ROOT / "assets"
STATIC_DIR = ROOT / "static"

GIFFORD_HEIC_DIR = DATA_DIR / "gifford" / "refs"
GIFFORD_REFS_DIR = ASSETS_DIR / "gifford_refs"
GIFFORD_BRIEF = DATA_DIR / "gifford" / "character-brief.json"
GIFFORD_BOARD_PROMPT = DATA_DIR / "gifford" / "board_prompt.txt"

JOY_ROOT = DATA_DIR / "merchants" / "joyprotyn"
JOY_OUT = JOY_ROOT / "schemes"
JOY_A = JOY_OUT / "clucky_joy"
JOY_B = JOY_OUT / "buzz_calci"

# ── 通用商家接入（Proil 适配器 · 无参考图 T2I，验证「非 Joyprotyn 商家 onboarding」）──
PROIL_ROOT = DATA_DIR / "merchants" / "proil"
PROIL_OUT = PROIL_ROOT / "schemes"
PROIL_A = PROIL_OUT / "grubby"
PROIL_B = PROIL_OUT / "henri"
PROIL_CONSOLIDATED = PROIL_ROOT / "products.json"

# 双角色方案卡的中文详情（concept-brief.json 仅有英文字段；中文商家看着更顺）。
# 按 scheme_name 覆盖；缺失则回退英文 tts_live_strategy_en。
# 每个方案给「设计方向 / 性格气质 / 外形配色 / 卖点承接 / 直播场景」，让商家看懂再确认。
JOY_IP_ZH = {
    "CoopCompanion": {
        "summary": "亲和陪伴型主播：用「养鸡人」的共同身份拉近距离，暖心讲解、日常护理科普，适合建立信任与复购。",
        "use": "多 SKU 轮播 · 每日护鸡小贴士 · 社区暖心陪聊",
        "direction": "走「邻家养鸡人」的亲和陪伴路线，主打真实感与信任，弱化促销感。",
        "personality": "温暖、耐心、接地气，像一位懂行的养鸡好邻居。",
        "appearance": "蓬松奶油色母鸡形象，草绿针织围巾呼应草地绿品牌色；Q 版设计师玩具比例，适合直播画中画。",
        "selling": "以「天然 · 蛋质 · 羽毛健康」串起全线产品，讲护理、讲日常，多 SKU 都能自然带。",
        "scene": "清晨鸡舍生活场景：木质鸡舍、鸡窝与鸡蛋道具、金色晨光。",
    },
    "BSF_NutritionBuddy": {
        "summary": "爆品转化型主播：可爱的营养科普小专家，把虫饲料讲明白，主打高钙高蛋白卖点，适合冲爆款。",
        "use": "爆品闪购 · 钙质/蛋白对比讲解 · 换羽期营养推荐",
        "direction": "走「营养科普小专家」的爆品转化路线，用数据和对比讲清卖点，强化冲动转化。",
        "personality": "机灵、专业、有说服力，像会讲干货的营养小老师。",
        "appearance": "拟人化黑水虻幼虫吉祥物，明快高饱和配色，胸前小徽章强调「高钙高蛋白」；表情夸张好记。",
        "selling": "聚焦爆品 BSFL 的 43% 蛋白、6% 钙、85 倍钙质对比，主打单品冲量。",
        "scene": "干净科普棚拍：对比数据面板、产品特写、明亮打光。",
    },
    # A vs B 一句话差异，帮商家快速取舍
    "_diff": "方案 A 偏「建信任·稳复购」，适合长期陪伴型直播；方案 B 偏「讲卖点·冲爆款」，适合爆品闪购。两者可都保留，按场景切换出镜。",
}

# ── 角色版定制（结构化 5 选 2）────────────────────────────────────────────
# 共用模块（始终产出，不让选）：五视图 + 细节图。
PERSONA_COMMON_MODULES = {
    "views": ["正视图", "左视图", "右视图", "后视图", "3/4 视图（各视图高度统一）"],
    "details": ["面部", "口鼻", "耳朵", "帽子/斗篷", "胸前织带与徽章", "手脚", "背部垂坠"],
    "en": (
        "COMMON MODULES (always render): five-view turnaround — front / left / right / back / three-quarter, "
        "all views at uniform height; plus detail callouts — face, muzzle, ears, hat or cloak, "
        "chest ribbon and emblem, hands and feet, back drape. "
    ),
}
# 个性化模块：商家从 5 个维度里选 1–2 个（建议 2 个）；每个选中的维度可多选值，
# 也可自定义值（不限数量）；未选中的维度用角色原设定。
PERSONA_MAX_DIMS = 2
PERSONA_MIN_DIMS = 1
PERSONA_DIMENSIONS = [
    {
        "id": "action",
        "label": "动作",
        "options": [
            {"id": "sit", "label": "坐姿端正", "en": "sitting upright and poised"},
            {"id": "wave", "label": "挥手", "en": "waving hello to camera"},
            {"id": "hold_book", "label": "抱书", "en": "holding a book"},
            {"id": "hold_orb", "label": "抱魔法球", "en": "holding a glowing orb"},
            {"id": "tilt", "label": "歪头", "en": "cute head tilt"},
            {"id": "cast", "label": "施法", "en": "casting-a-spell gesture"},
            {"id": "run", "label": "奔跑", "en": "running pose"},
            {"id": "stand", "label": "站立", "en": "standing pose"},
            {"id": "prone", "label": "趴姿", "en": "lying prone"},
            {"id": "lie", "label": "躺姿", "en": "lying on back relaxed"},
        ],
    },
    {
        "id": "expression",
        "label": "表情",
        "options": [
            {"id": "calm", "label": "平静", "en": "calm expression"},
            {"id": "smile", "label": "微笑", "en": "gentle smile"},
            {"id": "shy", "label": "害羞", "en": "shy blush"},
            {"id": "serious", "label": "认真", "en": "serious focused look"},
            {"id": "curious", "label": "好奇", "en": "curious look"},
            {"id": "surprised", "label": "惊讶", "en": "surprised expression"},
            {"id": "pouty", "label": "委屈", "en": "aggrieved pouty face"},
            {"id": "sleepy", "label": "困困的", "en": "sleepy drowsy face"},
            {"id": "happy", "label": "开心", "en": "happy cheerful grin"},
            {"id": "mystery", "label": "神秘微笑", "en": "mysterious smile"},
        ],
    },
    {
        "id": "scene",
        "label": "场景",
        "options": [
            {"id": "studio", "label": "纯白棚拍", "en": "pure white studio backdrop"},
            {"id": "sheet", "label": "角色设定板", "en": "character model-sheet layout backdrop"},
            {"id": "academy", "label": "魔法学院", "en": "magic academy setting"},
            {"id": "library", "label": "图书馆", "en": "cozy library setting"},
            {"id": "forest", "label": "月夜森林", "en": "moonlit forest setting"},
            {"id": "meadow", "label": "星光草地", "en": "starlight meadow setting"},
            {"id": "lab", "label": "实验室", "en": "clean lab setting"},
            {"id": "dorm", "label": "宿舍", "en": "cozy dorm-room setting"},
            {"id": "festival", "label": "节日场景", "en": "festive holiday setting"},
        ],
    },
    {
        "id": "prop",
        "label": "道具",
        "options": [
            {"id": "book", "label": "魔法书", "en": "a spellbook"},
            {"id": "wand", "label": "魔杖", "en": "a wand"},
            {"id": "crystal", "label": "水晶球", "en": "a crystal ball"},
            {"id": "lamp", "label": "油灯", "en": "an oil lamp"},
            {"id": "scroll", "label": "卷轴", "en": "a scroll"},
            {"id": "potion", "label": "药水瓶", "en": "a potion bottle"},
            {"id": "gift", "label": "礼物盒", "en": "a gift box"},
            {"id": "bouquet", "label": "花束", "en": "a bouquet"},
            {"id": "starlight", "label": "星星灯", "en": "string star lights"},
        ],
    },
    {
        "id": "outfit",
        "label": "服装",
        "options": [
            {"id": "original", "label": "原版还原", "en": "original outfit faithfully preserved"},
            {"id": "academy", "label": "学院版", "en": "academy-uniform themed variant"},
            {"id": "holiday", "label": "节日版", "en": "holiday themed variant"},
            {"id": "starmoon", "label": "星月刺绣版", "en": "star-and-moon embroidered variant"},
            {"id": "winter", "label": "冬季版", "en": "winter cozy variant"},
        ],
    },
]
# 智能默认（带货友好）：先给 2 个维度各 1 个值，商家可直接确认，也可加值 / 换维度 / 自定义。
# 结构：{dim, values:[...值id], custom:[...自定义文本]}；values 可多选、custom 可多条。
PERSONA_DEFAULTS = [
    {"dim": "action", "values": ["wave"], "custom": []},
    {"dim": "expression", "values": ["smile"], "custom": []},
]

MAX_REVISE = 3
IMAGE_SIZE = "1024x1536"

# RightAPI gpt-image-2 异步任务参数
IMAGE_HTTP_TIMEOUT = 360          # 提交后轮询任务的总时限（秒）
IMAGE_POLL_INTERVAL = 3           # 异步任务轮询间隔（秒）
IMAGE_MAX_ATTEMPTS = 3            # 含首次在内的总尝试次数（网络/超时类失败才重试）
IMAGE_RETRY_BACKOFF = [8, 20]     # 第 2、3 次尝试前的等待秒数（指数退避）
REF_MAX_DIM = 1536               # I2I 参考图最长边像素；与前端上传预处理(1536/q0.9)对齐，
                                 # 使已达标的图跳过服务端二次 sips 压缩，避免 JPEG 二次级联
REF_JPEG_QUALITY = 90            # 参考图压缩 JPEG 质量（仅回退降采样路径用；与前端 q0.9 一致）
VISION_MAX_DIM = 1280            # 识图（vision）内联图最长边像素：识别外观特征足够，payload 降约 5-8 倍
VISION_JPEG_QUALITY = 85         # 识图内联 JPEG 质量（比 I2I 低，换更小 payload / 更快识别）

# 对外产品名（用户可见）vs 内部模型名（日志/工程）
AGENT_DISPLAY_NAME = "角色设计师"
AGENT_INTERNAL_MODEL = "GPT5.5"
PAINTER_DISPLAY_NAME = "绘画师"
IMAGE_INTERNAL_MODEL = "gpt-image-2"

# 对商家的称呼（跨平台直播电商语境，亲切可爱）
USER_ADDRESS = "商家朋友"          # 句首常用称呼
USER_ADDRESS_WARM = "亲爱的商家朋友们"  # 开场 / 欢迎语用

# ── 多 Agent 外壳（anya 召唤层）· P0 骨架 ────────────────────────────────
# 全部为「加法」：AGENTS_ENABLED=False 时系统与单一角色设计链路 100% 一致。
# anya 只做「开场总起白 + 记忆(meta.assets) + 技能召唤」，角色设计能力仍原封调用现有链路（适配器模式）。
AGENTS_ENABLED = True              # 总开关；置 False 立即回退到今天的行为
HOST_DISPLAY_NAME = "AI LIVE"      # 主持/召唤员对外名（chat 头 + 开场白 speaker）
HOST_INTERNAL_MODEL = "GPT5.5"

# 下游 Agent 对外名（对商家可见；内部模型仅日志/工程用）
VOICE_DISPLAY_NAME = "声音设计"
VOICE_INTERNAL_MODEL = "ElevenLabs"
# 西语默认不生成：US 商家默认仅美式英语；需要西语再显式开启（VOICE_ES_ENABLED=True）。
VOICE_ES_ENABLED = False
VOICE_LANGS = ["en-US"]            # 默认仅美式英语（开西语后运行时追加）
# 声音设计算子（MaaS Runner 内网，非公网直连 ElevenLabs）
VOICE_DESIGN_ALGO = "elevenlabs-v3-voice_design"
VOICE_DESIGN_MODEL = "eleven_ttv_v3"
VOICE_TTS_ALGO = "tts"
VOICE_TTS_MODEL = "eleven_v3"
VOICE_SAMPLE_SECONDS = 15
VOICE_RUNNER_TIMEOUT = 360
# 语轨定义：key 用于文件名/脚本键；tts_lang 传给算子；label 对外显示；enabled 控制是否默认生成。
# 西语默认关（enabled 由 VOICE_ES_ENABLED 决定），避免双语让等待翻倍。
VOICE_TRACKS = [
    {"key": "en", "label": "美式英语", "tts_lang": "en", "enabled": True},
    {"key": "es", "label": "西班牙语", "tts_lang": "es", "enabled": VOICE_ES_ENABLED},
]


def enabled_voice_tracks():
    """当前启用的语轨（西语默认关；VOICE_ES_ENABLED=True 时才含西语）。"""
    return [t for t in VOICE_TRACKS if t.get("enabled")]
PLATE_DISPLAY_NAME = "直播贴片"
PLATE_INTERNAL_MODEL = "gpt-image-2"  # 前景/背景透明贴片，与角色设计共用出图链路
# 直播贴片：背景整屏 T2I + 前景商品品红底 I2I → ffmpeg colorkey 抠像成透明 PNG
PLATE_IMAGE_SIZE = "1024x1536"        # 9:16 竖屏直播画幅
PLATE_CHROMA_HEX = "0xFF00FF"         # 前景抠像用纯品红底（原生品红，非 flood-fill）
PLATE_COLORKEY_SIMILARITY = 0.22      # colorkey 相似度（越大抠得越狠；商品贴片取中值）
PLATE_COLORKEY_BLEND = 0.10           # 边缘羽化
VIDEO_DISPLAY_NAME = "样例视频"
VIDEO_INTERNAL_MODEL = "seedance-2.0"  # 15s 静音样片 + ffmpeg 混音
VIDEO_MODEL = "seedance-2.0"
# 样例视频：seedance-2.0 I2V 静音片（首帧=角色形象）→ ffmpeg 混入声音设计的配音
VIDEO_ALGO = "seedance-2.0"
# 方案A（R2V·对齐金标准 reference_stack）：不再把整张设定板当首帧（I2V 会「动的设定板」）。
# 先从设定板抠出单张 hero 立绘，连同背景版作为 reference_image 喂给 seedance R2V 合成直播预告；
# R2V 不可用时自动兜底 I2V，但首帧用 hero 立绘（绝不用整张设定板）。
VIDEO_MODE = "r2v"                     # r2v（默认）/ i2v（兜底）
VIDEO_RATIO = "9:16"                   # 竖屏直播预告
VIDEO_DURATION = 15                    # 直播预告时长（秒），与 15s 口播对齐；seedance 支持 4-15
VIDEO_MAX_REFS = 6                     # reference_image 上限（schema 允许 9，留余量）
VIDEO_SCENARIO = "demo"               # 异步 submit 必带 scenario
VIDEO_RUNNER_TIMEOUT = 1200           # 异步出片轮询上限（秒）
VIDEO_POLL_INTERVAL = 10
VIDEO_AUDIO_TRACK = "en"              # 混入哪条配音轨（默认美式英语）
VIDEO_HERO_QUALITY = "high"           # hero 立绘出图质量
VIDEO_UPSCALE_HEIGHT = 1920           # 成片高度：seedance 原生约 720p，混音时 lanczos 上采样到 1080×1920 与金标准分辨率看齐（0=不放大）
# 成片统一交付尺寸：强制 1080×1920 竖屏 9:16（scale increase + crop 硬保证，
# 无论 seedance 返回什么分辨率/宽高比都对齐，且不出黑白边/letterbox）。
VIDEO_OUT_W = 1080
VIDEO_OUT_H = 1920

# ── 可编辑叠层（CTA / 倒计时）──────────────────────────────────────────────
# 直播预告成片上合成「品牌名 + 卖点 CTA + 开播倒计时」。不再靠 seedance 留白，
# 由 ffmpeg drawbox/drawtext 合成到全画幅成片上；配置随 video 资产返回，前端可编辑后重渲染。
VIDEO_OVERLAY_ENABLED = True
# 叠层字体：必须含 CJK 字形，否则中文品牌/CTA 会渲染成 ▯▯▯ 豆腐块。
# SFNS/Helvetica 仅 Latin → 弃用；STHeiti/Hiragino 为 macOS 自带中日字体，全字形覆盖。
def _first_font(*paths: str) -> str:
    override = os.environ.get("AVATARS_FONT", "")
    for path in (override, *paths):
        if path and Path(path).is_file():
            return path
    return ""


VIDEO_OVERLAY_FONT = _first_font(
    str(ROOT / "assets" / "fonts" / "NotoSansCJK-Regular.ttc"),
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
VIDEO_OVERLAY_FONT_FALLBACK = VIDEO_OVERLAY_FONT
VIDEO_OVERLAY_DEFAULT = {
    "show": True,
    "brand": "",                       # 品牌/主播名（空→用角色 host_name）
    "cta": "Shop Now",                 # 卖点 / 行动号召
    "countdown_from": 300,             # 开播倒计时起始秒（300=05:00；0=不显示倒计时）
    "countdown_label": "LIVE IN",      # 倒计时前缀
    "accent": "0xFF2D55",              # 主题色（倒计时/描边）
}

# ── 性能开关 ─────────────────────────────────────────────────────────────
# 角色 Save 后并行预生成声音 + 贴片：商家点召唤时多半已就绪，省串行等待。
PREFETCH_AFTER_SAVE = True
# 向导 coaching 文案异步：先秒出兜底文案渲染画布，gpt-5.5 润色在后台完成后再替换，
# 去掉「点击到出图前空等 ~55s」的串行 LLM 等待。
COACH_ASYNC = True

# 角色设计（主链路本体）在 Agent 列表里的对外描述——它不是「下游」，始终可用。
CHARACTER_DISPLAY_NAME = "角色设计"
CHARACTER_AGENT = {
    "key": "character",
    "display": CHARACTER_DISPLAY_NAME,
    "icon": "⚡",
    "desc": "立形象：参考图复刻 / 从商品构思",
    "depends": [],
}

# 可召唤的下游 Agent 注册表（P0 为 stub；P1-P3 逐个落地真实能力）。
# depends：软依赖（会话内提示 + 一键召唤，不 hard block）。
AGENT_REGISTRY = {
    "voice": {"display": VOICE_DISPLAY_NAME, "icon": "🎙️", "depends": ["character"], "desc": "美式英语配音（西语可选）"},
    # plate 只硬依赖角色；无商品 → 仅背景降级（product 为软增强，不再列为硬依赖）。
    "plate": {"display": PLATE_DISPLAY_NAME, "icon": "🖼️", "depends": ["character"], "desc": "直播背景（有商品再加透明前景贴片）"},
    "video": {"display": VIDEO_DISPLAY_NAME, "icon": "🎬", "depends": ["character", "voice", "plate"], "desc": "15s 竖屏直播预告"},
}
# 软依赖缺失时的召唤话术（对外，亲切；禁止暴露模型名）
AGENT_DEP_HINTS = {
    "character": "还没有角色哦，要我先叫 ⚡ 角色设计 来把形象立起来吗？也可以直接口述性格，我先记下。",
    "product": "还差商品信息，走「无参考图 · 从商品构思」选 1–3 个 SKU，我就能接着做。",
    "voice": "还差【声音】，点 🎙️ 声音设计 我帮你叫来，也可以先用占位音看节奏。",
    "plate": "还差【前景贴片】，点 🖼️ 直播贴片 我帮你叫来。",
}

# 绘画师进度话术兜底（GPT5.5 不可用时）——6 段，把 ~2 分钟等待拆成好玩的绘画工序
PAINTER_PROGRESS_FALLBACK = [
    {
        "title": "绘画师开工啦",
        "bullets": [f"{USER_ADDRESS}，绘画师打开颜料盒，把今日要用的颜色一字排开～", "先把您的角色设定贴在画架旁，边看边画。"],
        "footer": "🎨 绘画师绘制中",
    },
    {
        "title": "起稿打轮廓",
        "bullets": [f"{USER_ADDRESS}，铅笔稿先行，头身比例量一遍，胖乎乎最讨喜。", "轮廓稳住，后面才不跑偏。"],
        "footer": "🎨 绘画师绘制中",
    },
    {
        "title": "正在紧密勾线",
        "bullets": [f"{USER_ADDRESS}，绘画师弯着腰勾线，五官和配件一点点清晰起来。", "帽顶、毛绒、小徽章都在同步跟进。"],
        "footer": "🎨 绘画师绘制中",
    },
    {
        "title": "铺色与晕染",
        "bullets": [f"{USER_ADDRESS}，颜料铺上去啦，正在做柔和晕染和暖光。", "对照您选的风格配色，细节不跑偏。"],
        "footer": "🎨 绘画师绘制中",
    },
    {
        "title": "抠细节加高光",
        "bullets": [f"{USER_ADDRESS}，毛发一缕缕加高光，蓬松感出来了。", "表情矩阵一格格对齐，喜怒都要到位。"],
        "footer": "🎨 绘画师绘制中",
    },
    {
        "title": "上光收尾",
        "bullets": [f"{USER_ADDRESS}，铺最后一层光泽，画面透亮起来，马上请您对照验收！", "9:16 安全边距再核一遍，稳稳的。"],
        "footer": "🎨 绘画师绘制中",
    },
]

# 风格库单一真理源 — 运行时由 style_library_service 读取 风格库/manifest.json
STYLE_LIBRARY_DIR = DATA_DIR / "style_library"
# 核心产品逻辑（2026-07-14）：两种模式都只选【1 个】视觉风格。
# 场景1（有参考图·1:1 复刻）形象已锁定；场景2（无参考图）也统一单选，避免「融合/二选一」歧义。
FLOW_STYLE_MAX_SELECT = 1
# 有参考图场景智能默认最贴合的呈现风格——毛绒玩偶 → 商业绒毛 IP 摄影（style_id=01），商家可换。
GIFFORD_STYLE_MAX_SELECT = 1
GIFFORD_DEFAULT_STYLE_ID = "01"

# 生图 prompt 脱敏（白名单策略）：只脱「内部代号 / 非商家自有的第三方专名」，
# 商家自己已授权的品牌 / IP 名（见 BRAND_ALLOWLIST）保留，可正常渲染到顶栏与包装。
# 顺序敏感：长短语在前，避免残留。仅做字符串替换，不改外部案例源文件。
#   · MINISO / Gifford / 吉福特：内部演示代号，成图不外露；
#   · 目录名（…数字人开播）：内部工程路径名，成图不外露；
#   · Joyprotyn / PROILGRUBS / Warhammer / JOYTOY / Imperial Fists：商家授权品牌，不脱敏。
IMAGE_PROMPT_SANITIZE = [
    ("MINISO Gifford Bear plush", "a premium plush collectible IP"),
    ("MINISO Gifford Bear", "a premium plush IP character"),
    ("Gifford Bear Friends", "the plush IP line"),
    ("Gifford Bear", "the plush character"),
    ("Gifford", "the character"),
    ("MINISO", "the brand"),
    ("吉福特熊", "毛绒角色"),
    ("吉福特", "该角色"),
    ("Joyprotyn数字人开播", "商家数字人开播"),
    ("Proil数字人开播", "商家数字人开播"),
]
# 商家授权、允许出现在成图（顶栏 info bar / 商品包装）里的品牌 / IP 名。
# 仅作说明与自检用；脱敏表已不再抹除这些名字。
BRAND_ALLOWLIST = [
    "Joyprotyn", "PROILGRUBS", "ProilGrubs", "Proil",
    "Warhammer", "JOYTOY", "Imperial Fists",
]
# 追加到 prompt 末尾的品牌规则：允许商家自有授权品牌自然出现，禁止臆造/渲染无关第三方品牌与 logo。
IMAGE_PROMPT_BRAND_GUARD = (
    " BRANDING RULE: the merchant's own authorized brand or IP name (as given in the character "
    "brief / product context) MAY appear naturally in the top info bar and on product packaging "
    "— do NOT blank it out. However, do NOT invent, borrow, or render any unrelated third-party "
    "brand, company, retailer, or logo that is not the merchant's own; if a brand field is unknown, "
    "keep it generic rather than fabricating a real one."
)
