# 账号数据拉取（只读）

独立的账号数据拉取工具：输入一个**新的登录二维码**，换取 Aime token → `GetUserPreviewApi` → `UserLoginApi` → 拉取账号的只读数据 → 自动 `UserLogoutApi`。

> 脱敏版：不包含任何真实 chipID、userId、服务器地址、密钥或账号数据。  
> 配置全部从 `.env` 读取，`.env` 已被 `.gitignore` 忽略。

## 安装与运行

```powershell
cd account_data
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# 在 .env 中填入你自己的 TITLE_* / AIME_* / CHIP_ID 等配置
python pull_account_data.py --qr "<84位的二维码文本>" --out data
```

或把二维码文本存到文件：`python pull_account_data.py --qr-file qr.txt --out data`。

二维码文本是扫码后得到的 84 字符（前 20 位前缀 + 64 位十六进制），不是二维码图片。

## 输出

`--out data` 会在 `data/`（已被 `.gitignore` 忽略）下保存：

- `GetUserDataApi__core.json` — 主存档
- 其余每个只读 API 的 `*.json` / `*.bin`
- `summary.json` — 每次调用 HTTP 状态、是否 JSON、errorId、文件索引以及 logout 响应

会拉取的只读类别包括：

- 账号：UserData / Extend / Option / Rating / Character / Charge / Activity / MissionData / LoginBonus / Ghost / Intimate / KaleidxScope / Course / Map / Portrait / Festa
- 成绩：UserMusic（全部 best score）
- 收藏/道具：Item（15 种 ItemKind）、Favorite、FavoriteItem、Recommend*、Rival*、ShopStock、ScoreRanking
- 好友/圈子：FriendBonus、FriendCheck、FriendSeasonRanking、Circle*、Region
- 游戏侧：GameSetting、GameEvent、GameCharge、GameRanking、GameMusicScore、GameKaleidxScope、GameNgMusicId、GameTournamentInfo、GameWeeklyData、GameFesta
- `Ping`

**不会调用**任何 `Upload*` / `Upsert*` 写接口；除登录/登出会话接口外，全部是只读 getter。

## 配置项（.env）

| 变量 | 说明 |
|---|---|
| `TITLE_BASE_URL` | Title servlet 的 base URL |
| `TITLE_API_PREFIX` / `TITLE_API_PARAM` | API 路径 md5 的两个附加参数 |
| `TITLE_AES_KEY` / `TITLE_AES_IV` | Title 请求 AES-CBC 密钥/IV |
| `MAI_ENCODING` | 请求头 Mai-Encoding，如 `1.60` |
| `TLS_VERIFY` | 1 校验证书；0 不校验（本地常见） |
| `TIME_SYNC_URL` | 用其 HTTP Date 头校正时间 |
| `AIME_GET_DATA_URL` / `AIME_USER_AGENT` / `AIME_SALT` | Aime `get_data` 的 URL、UA、盐 |
| `CHIP_ID` | 机台 chipID（11 位） |
| `AIME_OPEN_GAME_ID` / `AIME_TITLE_KEY` | Aime 请求的 openGameID / titlekey |
| `AIME_TZ_OFFSET_HOURS` | Aime timestamp 的时区偏移，默认 8 |

## 注意

- **需要新鲜二维码**：二维码有有效期，且只能使用一次；如果账号 `isLogin=true`，工具会在 Preview 阶段停止。
- 登录会话约 20 分钟 TTL；全量 getter 大约十几秒可以跑完。
- `summary.json` 及拉取结果属于个人数据；`data/`、`*.json` 探测结果均已排除在 git 之外，**不要提交真实账号数据**。
- 某些 API 在特定账号/参数下会返回 500（例如当前未开放或参数不完整），属正常——`summary.json` 会如实记录，不影响其它数据。
