# Virtual IP Customization Agent

虚拟 IP 定制 Agent 是一个面向商家内容生产场景的本地化 Demo。项目将「角色设计师」「绘画师」和直播素材生产流程整合在同一个工作台中，支持从参考图复刻或商品信息出发，生成可用于品牌直播、商品讲解和短视频预热的虚拟 IP 方案。

项目采用静态前端 + FastAPI 服务架构，内置商品数据、角色方案、12 套视觉风格库和离线 Python wheels。页面、服务、数据和素材均位于仓库内，可在 macOS 本地独立运行。

## 项目简介

传统虚拟 IP 定制链路通常需要在需求沟通、角色设定、视觉风格、出图返修和直播物料之间反复切换。本项目将这些步骤收敛为一个连续的 Agent 工作流：

- 用户通过聊天式入口选择创作模式、上传参考图或选择商品。
- Agent 根据输入生成角色方向、人格设定、视觉提示词和创作建议。
- 画布区域同步承载风格选择、角色预览、直播贴片、配音脚本和样例视频结果。
- 本地会话保存用户上传、生成图片、音频与视频，便于复盘和下载交付。

适用场景：

- 商家虚拟主播形象定制
- 商品营销 IP 概念验证
- 品牌直播间角色与贴片物料生成
- 作品集中的 AI Agent 产品原型展示

## 核心功能

| 模块 | 功能 | 说明 |
|---|---|---|
| 角色创作 | 参考图复刻 / 商品构思 | 支持上传参考图，也可从内置商品数据出发生成 IP 方向 |
| 商品选择 | JoyProtyn 商品库 | 内置 3 个商品样例，包含商品图与结构化商品信息 |
| 风格库 | 12 套视觉风格 | 支持搜索、标签筛选、最近使用和收藏；每套风格包含封面、样例图和提示词 |
| 角色定制 | 人格维度与自定义补充 | 支持围绕角色性格、表达方式和业务定位进行补充调整 |
| Prompt 编辑 | 生成提示词可编辑 | 出图前可查看、重置和修改提示词，保留人工把控入口 |
| AI 生图 | 角色图与直播贴片 | 通过 RightAPI 调用 `gpt-image-2` 生成视觉结果 |
| 声音设计 | 口播脚本与配音 | 支持生成直播口播脚本，并对接 MaaS ElevenLabs 算子 |
| 样例视频 | 15s 竖屏直播预告 | 支持生成样例视频，视频合成依赖 MaaS Seedance 与本地 `ffmpeg` |
| 本地交付 | 文件下载与会话保存 | 生成结果保存在 `sessions/`，可通过页面下载 |

## 技术栈

| 层级 | 技术 |
|---|---|
| 前端 | HTML / CSS / Vanilla JavaScript |
| 后端 | Python 3.9+ / FastAPI / Uvicorn |
| 图像处理 | Pillow |
| 大模型 | RightAPI `gpt-5.5` |
| 生图模型 | RightAPI `gpt-image-2` |
| 视频能力 | MaaS Runner / Seedance / `ffmpeg` |
| 数据 | 本地 JSON、图片素材与风格库 manifest |

完整依赖边界见 [DEPENDENCIES.md](DEPENDENCIES.md)。

## 使用方法

### 1. 克隆项目

```bash
git clone https://github.com/coof-bao/Virtual-IP-Customization-Agent.git
cd Virtual-IP-Customization-Agent
```

### 2. 安装依赖

macOS 可直接执行：

```bash
./setup.command
```

脚本会创建本地 `.venv` 并安装所需 Python 依赖。仓库内已包含一组离线 wheels，普通体验不依赖 Node.js。

### 3. 配置模型密钥

执行配置脚本：

```bash
./configure.command
```

按提示输入 RightAPI API Key。脚本会将密钥写入用户级配置：

```text
~/.config/avatars-studio/env
```

也可以手动设置环境变量：

```bash
export RIGHTAPI_API_KEY="your-api-key"
export RIGHTAPI_LLM_MODEL="gpt-5.5"
export RIGHTAPI_IMAGE_MODEL="gpt-image-2"
```

### 4. 启动服务

```bash
./start.command
```

启动后浏览器访问终端显示的地址，默认：

```text
http://127.0.0.1:8765
```

如果 `8765` 已被占用，启动脚本会自动切换到空闲端口。

停止服务：在启动终端按 `Control+C`。

### 5. 基础操作流程

1. 进入页面后选择创作模式：参考图复刻或商品构思。
2. 上传参考图，或从 JoyProtyn 商品库中选择商品。
3. 在风格库中选择一个视觉风格。
4. 根据 Agent 提示补充角色定位、人格特征和表达偏好。
5. 检查并调整生成提示词。
6. 生成角色图、直播贴片、配音或样例视频。
7. 在画布区预览结果，并下载所需素材。

## 环境自检

```bash
.venv/bin/python scripts/check_environment.py --deep
```

结果说明：

- `PASS`：能力可用。
- `WARN`：非基础能力缺失，例如视频或在线模型能力不可用。
- `FAIL`：基础启动阻塞，需要先处理依赖或配置问题。

## 运行验证

服务启动后执行：

```bash
.venv/bin/python scripts/smoke_test.py
```

脚本会验证健康检查、风格库、两种创作模式和内置商品数据。

## 项目结构

```text
data/                        内置商品、角色方案与 12 套风格库
server/                      FastAPI 服务与 Agent 编排逻辑
static/                      前端页面、样式和静态资源
sessions/                    本地运行时会话与生成结果
wheels/                      离线 Python 依赖包
scripts/check_environment.py 环境预检
scripts/smoke_test.py        启动后冒烟验证
scripts/build_delivery.py    独立交付包构建脚本
configure.command            RightAPI 密钥配置
setup.command                首次安装脚本
start.command                日常启动脚本
```

## 重新打包

```bash
.venv/bin/python scripts/build_delivery.py
```

产物会写入 `dist/`，并同步生成 SHA256 校验文件。打包默认排除历史会话、用户上传、日志、缓存和项目 `.env`。

如需生成受控审查包：

```bash
.venv/bin/python scripts/build_delivery.py --include-project-env
```

该模式会包含项目 `.env`，仅适用于受控评审场景，不建议公开发布。
