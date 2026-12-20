# maimaidx(sdgb) 工具集

面向 `maimaidx(sdgb)` 的两个独立小工具，全部为**脱敏公开代码**：

```
maimaidx-sdgb/
├─ poweron_tool/      # 项目 1：输入机台编号 → PowerOn → 店铺/地区/游戏日
└─ account_data/      # 项目 2：扫码登录 → 只读拉取账号数据 → 登出
```

> 本仓库**不包含**真实 chipID、userId、账号数据、服务器地址、AES key/IV、店铺名或任何探测/抓包结果。
> 所有部署相关参数均由各项目自己的 `.env` 提供；`.env`、输出数据和抓包文件已在 `.gitignore` 中排除。

## 项目 1 — `poweron_tool`

输入 11 位机台编号，通过可配置的 PowerOn 端点查询所属省份 / 店铺 / 游戏日，自动填充页面表单。

- `poweron.html` — 深色查询页面
- `poweron_server.py` — 本地同源代理（处理加密请求与 CORS）
- 运行：

```powershell
cd poweron_tool
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# 填自己的 POWERON_URL / POWERON_TITLE_ID / POWERON_AUTH_KEY_HEX / POWERON_AUTH_IV_HEX
python poweron_server.py
# 打开 http://127.0.0.1:18787/
```

来源/协议思路参考公开的 AllNet Auth-Lite 实现（AES-CBC + query string）。详细字段说明见 `poweron_tool/README.md`。

## 项目 2 — `account_data`

输入一个**新鲜二维码**，完成 Aime token 交换 → Preview → Login → 只读拉取账号数据 → Logout。

- `pull_account_data.py` — 单文件工具
- 运行：

```powershell
cd account_data
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# 填自己的 TITLE_* / AIME_* / CHIP_ID 等
python pull_account_data.py --qr "<84位二维码文本>" --out data
```

拉取内容包括：UserData / Extend / Option / Rating / Character / Charge / Activity / Mission / Music（全部 best score）/ Item（按 ItemKind）/ Favorite / Rival / Circle / Friend* / Recommend* / Region / 以及 GameSetting 等只读接口。只调用 `UserLoginApi`、`UserLogoutApi` 和只读 getter，**不调用任何 Upload/Upsert 写接口**。

输出在 `data/<timestamp>/`（已被 gitignore），含每个 API 的 JSON 与 `summary.json`。

## 安全与免责声明

- 运行时请复制 `.env.example` 为 `.env` 并填入**你有权使用的**配置；不要把 `.env`、真实账号数据、抓包、探测结果提交到 GitHub。
- 本仓库只做机台/账号数据的查询说明与工具实现，不包含任何绕过付费、修改存档或未授权访问的代码。
- 请遵守相关服务条款与当地法律，仅查询你有权查询的账号和机台信息。
