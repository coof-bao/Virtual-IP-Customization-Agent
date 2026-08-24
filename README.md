# Avatars Studio 独立交付版

页面、Python 服务、商品数据、角色方案、商品图和 12 套风格库均位于该目录内部，不依赖原工作区路径。

## 快速启动

macOS 首次使用依次双击：

1. `setup.command`：安装本地 Python 环境。
2. `configure.command`：输入 RightAPI API Key；受控审查包已预置时可跳过。
3. `start.command`：启动服务。
4. 浏览器打开终端显示的地址，默认是 <http://127.0.0.1:8765>。

终端方式：

```bash
cd Avatars-Studio-Demo
./setup.command
./configure.command
./start.command
```

停止服务：在启动终端按 `Control+C`。

## 模型配置

- 大模型：`gpt-5.5`
- 生图模型：`gpt-image-2`
- 调用渠道：RightAPI
- 密钥位置：`~/.config/avatars-studio/env`；受控审查包也可使用项目 `.env`

`configure.command` 默认将密钥保存在当前用户目录并设置为 `600` 权限。也可直接设置 `RIGHTAPI_API_KEY` 环境变量。

开发调试时也支持项目根目录 `.env`。普通交付包明确排除该文件；带 `REVIEW_PACKAGE.md` 的受控审查包会按构建参数包含该文件。

## 可用范围

- 基础体验：两种角色创作模式、商品选择、上传、风格库、角色定制和本地会话。
- 大模型与生图：通过 RightAPI 调用 `gpt-5.5` 和 `gpt-image-2`。
- 声音与样例视频：继续使用 MaaS Runner；视频本地合成需要 `ffmpeg`。
- 视频结果：可直接下载 MP4，用于任意直播或内容平台。

完整依赖见 [DEPENDENCIES.md](DEPENDENCIES.md)。

## 环境自检

```bash
.venv/bin/python scripts/check_environment.py --deep
```

`FAIL` 表示基础启动阻塞；`WARN` 表示对应在线能力不可用，但不影响基础界面启动。

## 运行验证

服务启动后执行：

```bash
.venv/bin/python scripts/smoke_test.py
```

脚本会验证健康检查、12 套风格、两种模式及 3 个内置商品。

## 目录

```text
data/                        内置商品、角色方案与风格库
server/                      FastAPI 服务
static/                      前端页面与视觉资源
sessions/                    本机运行时会话
scripts/check_environment.py 环境预检
scripts/smoke_test.py         启动后冒烟验证
configure.command            RightAPI 密钥配置
setup.command                首次安装
start.command                日常启动
```

## 重新打包

```bash
.venv/bin/python scripts/build_delivery.py
```

产物写入 `dist/`，同时生成 SHA256 校验文件。历史会话、用户上传、QA 截图、日志和缓存均不会进入压缩包；仅显式使用 `--include-project-env` 构建受控审查包时包含项目 `.env`。
