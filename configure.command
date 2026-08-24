#!/usr/bin/env bash
set -euo pipefail

CONFIG_DIR="$HOME/.config/avatars-studio"
CONFIG_FILE="$CONFIG_DIR/env"

mkdir -p "$CONFIG_DIR"
chmod 700 "$CONFIG_DIR"

printf "请输入 RightAPI API Key（输入不会显示）: "
IFS= read -r -s API_KEY
printf "\n"

if [[ -z "$API_KEY" ]]; then
  echo "API Key 不能为空。"
  exit 1
fi
if [[ "$API_KEY" != sk-* ]]; then
  echo "API Key 格式不正确，应以 sk- 开头。"
  exit 1
fi

umask 077
{
  printf 'RIGHTAPI_API_KEY=%s\n' "$API_KEY"
  printf 'RIGHTAPI_LLM_MODEL=gpt-5.5\n'
  printf 'RIGHTAPI_IMAGE_MODEL=gpt-image-2\n'
} > "$CONFIG_FILE"
chmod 600 "$CONFIG_FILE"
unset API_KEY

echo "配置已保存到用户目录：$CONFIG_FILE"
echo "该文件不在项目和交付包内。"
