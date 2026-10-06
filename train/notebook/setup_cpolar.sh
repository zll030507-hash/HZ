#!/usr/bin/env bash
# 在 Notebook 上安装 cpolar（Linux 版，免安装，解压即用），放在持久目录 /mnt/workspace/cpolar
# 用法：bash train/notebook/setup_cpolar.sh
# 之后由用户自己执行（authtoken 是你的账号凭据，不要发给别人）：
#   /mnt/workspace/cpolar/cpolar authtoken <你的 authtoken>
#   nohup /mnt/workspace/cpolar/cpolar http 18000 > /mnt/workspace/eduvision/output/cpolar.log 2>&1 &
# 公网地址到 cpolar 网站后台"在线隧道列表"查看（https 开头的那个）
set -euo pipefail
mkdir -p /mnt/workspace/cpolar && cd /mnt/workspace/cpolar
URL=${CPOLAR_URL:-https://www.cpolar.com/static/downloads/releases/3.3.12/cpolar-stable-linux-amd64.zip}
curl -fsSL -o cpolar.zip "$URL"
python -m zipfile -e cpolar.zip .
chmod +x cpolar
./cpolar version || true
echo "cpolar 已安装：/mnt/workspace/cpolar/cpolar"
