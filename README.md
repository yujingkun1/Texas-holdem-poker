# Royal Hold'em Poker & Games Hub · 联机棋牌俱乐部 (V4)

一款支持**实时开麦语音**、**豪华 2D 椭圆牌桌**、**AI 牌手陪练**与**丰富牌桌互动**的联机德州扑克 Web 应用（Flask + Flask-SocketIO + WebRTC）。

> 基于开源项目 [Leo00-Jin/Texas-holdem-poker](https://github.com/Leo00-Jin/Texas-holdem-poker) 全面升级重构。

## Royal Games Hub

项目现在包含一个统一的多棋牌游戏大厅。访问 `/games` 即可从同一套品牌界面选择玩法并创建试玩房间。

| 玩法 | 房间规模 | 当前能力 |
| --- | --- | --- |
| 斗地主 | 3 人 | 54 张牌、发牌、牌型识别、出牌校验、炸弹与火箭比较、轮转和计分 |
| 保皇 | 5 人 | 双副牌发牌、皇帝与保副角色抽取、基础出牌校验和计分 |
| 够级 | 6 人 | 双副牌发牌、够级桌人数、出牌校验、轮转和计分 |
| UNO | 2–10 人 | 标准 108 张牌、变色、跳过、反转、+2、+4、摸牌和胜负计分 |
| 山麻 | 4 人 | 136 张牌、标准胡牌、七对、摸牌、打牌和基础番数 |
| 川麻 | 4 人 | 108 张牌、换三张、定缺、标准胡牌和基础番数 |

新玩法的规则模块位于 `game_modes/`，通过框架无关的 Python API 提供给 Flask 房间接口。新玩法已经接入 Socket.IO 多人房间，支持多人状态同步、聊天、语音信令、邀请链接和断线重连。房间状态当前保存在进程内，适合单实例部署和快速牌局，后续可以再接入 Redis 做跨进程持久化。

### Multi-game API

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/api/games/catalog` | GET | 返回可选玩法和房间规模 |
| `/api/games/session` | POST | 创建一个实时游戏房间 |
| `/api/games/session/<id>` | GET | 读取房间状态 |
| `/api/games/session/<id>/join` | POST | 通过房间码加入或重连 |
| `/api/games/session/<id>/action` | POST | 执行出牌、摸牌、过牌、打牌、换三张或胡牌 |

### Socket.IO events

房间客户端使用同一条 `/poker/socket.io` 连接。

- `hub_join` 加入房间或重连
- `hub_state` 接收按玩家过滤后的手牌和房间状态
- `hub_action` 执行出牌、摸牌、过牌、打牌或胡牌
- `hub_chat` 与 `hub_chat_message` 同步房间聊天
- `hub_voice_*` 负责 WebRTC 信令、语音状态和 HTTPS 中继音频

示例请求如下。

```bash
curl -X POST https://47.108.196.102/poker/api/games/session \
  -H 'Content-Type: application/json' \
  -d '{"mode":"mahjong","variant":"chuanma","host":"Alice"}'
```

### Repository presentation

- 产品定位是一个面向中文牌友的轻量级联机棋牌俱乐部。
- 德州扑克提供完整桌面体验、语音、AI 陪练、社交互动和移动端布局。
- 多棋牌游戏大厅提供统一入口，规则模块独立测试，Socket.IO 房间实时同步状态。
- 所有前端资源均在仓库内，部署时不依赖外部 CDN。
- 新大厅使用本地牌面渲染器，扑克牌、UNO 牌和麻将牌均按真实牌面风格展示，不再使用字母占位格。

## ✨ 核心特性

### 🎙️ 实时语音开麦（WebRTC + 兼容中继双模）
- **一键开麦 / 闭麦**：内置自由麦与**按住说话（PTT，桌面端按住 `Space` 空格键）**双模式，快捷键 `M` 快速开关麦。
- **说话声波反馈**：基于 Web Audio API 实时检测语音电平，说话时玩家头像周围亮起动态绿色光环，HUD 显示实时音频波纹与电平条。
- **独立音量控制**：支持房间一键静音、按玩家单独屏蔽语音。
- **双模防穿透失败**：优先使用 WebRTC P2P 低延迟音频（内置国内友好 STUN 服务器）；遇到严格对称 NAT / 4G/5G 无法穿透时，自动或手动切换至 HTTPS 443 Socket.IO 兼容中继模式。

### 🃏 豪华牌桌 UI 与沉浸式体验
- **2D 椭圆实木绒布牌桌**：最多支持 9 人同桌，桌面端环绕入座（自己始终固定在底部中心位），移动端自动切换为紧凑双列 + 底部大拇指操控坞。
- **3 套牌桌主题实时切换**：经典祖母绿 / 皇家午夜蓝 / 蒙特卡洛酒红。
- **3D 翻牌与胜牌高亮**：支持公共牌/底牌 3D 翻牌动画、庄家 `D` 筹码标记、行动倒计时圆环、摊牌最佳 5 张获胜牌金色高亮、赢池礼花特效与实时中文牌力提示。
- **零外部 CDN 依赖**：本地打包 `socket.io.min.js`，国内网络秒开。

### 🎉 娱乐性与社交玩法
- **AI 牌手随时凑局**：房主可在等待阶段一键添加不同打法风格的 AI 牌手（鲨鱼哥 / 稳健叔 / 狂人杰 / 读牌师等），单人也能立即开局。
- **互动扔道具**：点击任意对手头像即可投掷 `🍅 番茄`、`🌹 玫瑰`、`🥂 敬酒`、`💣 炸弹`、`🐟 咸鱼`、`👑 皇冠`，含飞行动画、爆裂特效与合成音效。
- **快捷表情 & 牌桌弹幕聊天**：内置快捷表情、经典语音台词、实时聊天抽屉、弹幕开关与完整行动战报日志。
- **猎兔看牌（Rabbit Hunt）& 亮牌炫耀（Show Hand）**：未到河牌提前结束时支持「猎兔」查看未发公共牌，对手全弃牌时赢家可选择亮牌炫耀。
- **Web Audio 合成音效**：发牌、翻牌、筹码碰撞、叩桌过牌、弃牌、All-in 重低音、赢池欢呼与读秒滴答声全套内置。

### 🛠️ 实用对局工具
- **公开大厅 & 邀请直达链接**：支持头像/底色自定义、4 档盲注预设、行动限时配置（超时自动过牌/弃牌）、公开大厅一键入座及 `?join=房间码` 邀请链接。
- **快捷下注面板**：支持 `最小` / `1/3池` / `1/2池` / `2/3池` / `满池` / `ALL-IN` 快捷加注与桌面快捷键（`F` 弃牌、`C` 过牌/跟注、`R` 加注、`M` 开关麦）。
- **一键补码 & 盈亏战绩榜**：输光后支持一键补码，自动记录总买入、净盈亏、胜率与最大底池；内置德州牌型大小速查表。

---

## 🚀 本地运行

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

访问 `http://127.0.0.1:5000` 即可开始游戏。

### 运行自动化测试

```bash
python test_poker.py
```

---

## 🌐 生产环境部署（Gunicorn + Gevent + Nginx HTTPS）

> 浏览器调用麦克风（`getUserMedia`）需要 **HTTPS** 或 `localhost` 安全上下文，线上部署建议配合 Nginx HTTPS 反向代理。

```bash
APP_BASE_PATH=/poker SOCKETIO_ASYNC_MODE=gevent \
gunicorn -k geventwebsocket.gunicorn.workers.GeventWebSocketWorker -w 1 \
  --bind 127.0.0.1:8098 --timeout 120 app:app
```

Nginx 子路径反代示例（`/poker/`）：

```nginx
location = /poker {
    return 301 /poker/;
}
location ^~ /poker/socket.io/ {
    proxy_pass http://127.0.0.1:8098/socket.io/;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
    proxy_set_header X-Script-Name /poker;
    proxy_read_timeout 3600s;
    proxy_buffering off;
}
location ^~ /poker/ {
    proxy_pass http://127.0.0.1:8098/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Script-Name /poker;
}
```
