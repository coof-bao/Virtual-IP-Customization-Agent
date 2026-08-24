# 依赖与交付边界

## 能力矩阵

| 能力 | 模型/实现 | 外部依赖 | 缺失时表现 |
|---|---|---|---|
| 基础界面与本地会话 | FastAPI + 静态前端 | Python 3.9+ | 无法启动 |
| 对话与参考图识别 | RightAPI `gpt-5.5` | API Key、互联网 | 使用内置文案或案例 brief 兜底 |
| 角色与贴片出图 | RightAPI `gpt-image-2` | API Key、互联网 | 生成失败，基础流程仍可浏览 |
| 声音设计 | MaaS ElevenLabs 算子 | MaaS Runner、有效登录态 | 配音失败 |
| 样例视频 | MaaS Seedance + RightAPI 单图 | MaaS Runner、API Key、`ffmpeg` | 出片或混音失败 |
| 视频交付 | 浏览器下载 MP4 | 无额外发布组件 | 可保存到本机 |

应用不依赖 Node.js、Playwright、浏览器账号登录态或第三方平台发布 SDK。

## 安装

基础依赖：

```bash
./setup.command
```

配置 RightAPI：

```bash
./configure.command
```

该脚本写入以下用户级配置，不进入项目目录：

```text
~/.config/avatars-studio/env
```

内容对应：

```text
RIGHTAPI_API_KEY=<your-key>
RIGHTAPI_LLM_MODEL=gpt-5.5
RIGHTAPI_IMAGE_MODEL=gpt-image-2
```

视频本地合成：

```bash
brew install ffmpeg
```

## 环境变量

| 变量 | 默认值 | 用途 |
|---|---|---|
| `RIGHTAPI_API_KEY` | 无 | RightAPI 鉴权，必填 |
| `RIGHTAPI_BASE_URL` | `https://www.rightapi.ai` | RightAPI 基础地址 |
| `RIGHTAPI_LLM_MODEL` | `gpt-5.5` | 大模型名 |
| `RIGHTAPI_IMAGE_MODEL` | `gpt-image-2` | 生图模型名 |
| `AVATARS_DATA_DIR` | `demo/data` | 内置业务数据目录 |
| `AVATARS_FONT` | 自动探测 | 视频叠层字体 |
| `FFMPEG` | 从 `PATH` 查找 | 自定义 ffmpeg 路径 |

配置读取优先级：进程环境变量 → 项目 `.env` → `~/.config/avatars-studio/env`。

## 平台说明

- 当前交付目标为 macOS。
- 离线 wheels 对应 macOS Apple Silicon + Python 3.9；其他版本会回退到包源安装。
- JPG/PNG 上传由 Pillow 处理。
- HEIC 上传依赖 macOS 自带 `sips`；其他系统应改用 JPG/PNG。
- 端口默认 `8765`；占用时自动选择空闲端口。

## 交付安全

- 不打包历史 `sessions/`、用户上传、生成结果、日志和 QA 资料。
- 不打包 `~/.config/avatars-studio` 或其他用户级凭证。
- 普通交付包明确排除项目 `.env`；受控审查包仅在显式使用 `--include-project-env` 时包含。
- 压缩包附带 `DELIVERY_MANIFEST.json` 和 SHA256 文件。
