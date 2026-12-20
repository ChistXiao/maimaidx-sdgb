# PowerOn 机台信息查询

输入机台编号（11 位），通过配置好的 PowerOn 端点查询该机台所属的店铺 / 地区 / 游戏日，并在页面里自动填充字段。

> 本公开版本不包含任何真实机台编号、服务器地址、密钥、账号数据或探测结果。  
> 所有部署相关参数由你自己的 `.env` 提供，`.env` 已被 `.gitignore` 忽略。

## 运行

```powershell
cd poweron_tool_public
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# 编辑 .env，填入你自己的 POWERON_URL / POWERON_TITLE_ID / POWERON_AUTH_KEY_HEX / POWERON_AUTH_IV_HEX
python poweron_server.py
```

浏览器打开 <http://127.0.0.1:18787/>，输入 11 位机台编号，点“查询 PowerOn”。

> 不要直接双击 `poweron.html`：浏览器跨域请求目标端点会被 CORS 拦截，必须经 `poweron_server.py` 本地同源转发。

## 配置项（.env）

| 变量 | 说明 |
|---|---|
| `POWERON_URL` | PowerOn 端点 URL（POST） |
| `POWERON_TITLE_ID` | 请求里的 `title_id` |
| `POWERON_TITLE_VER` | 页面默认的 `title_ver`（HTML 里可改） |
| `POWERON_AUTH_KEY_HEX` | AES-CBC key，HEX |
| `POWERON_AUTH_IV_HEX` | AES-CBC IV，HEX |
| `POWERON_USER_AGENT` | 可选；默认 `<title_id>;Windows/Lite` |
| `POWERON_PORT` | 可选；本地端口，默认 18787 |

## 请求格式（实现说明）

- `POST` 到 `POWERON_URL`，`Content-Type: application/x-www-form-urlencoded`
- 明文 query string：`title_id=<...>&title_ver=<...>&client_id=<11位编号>&token=<9位随机数>`
- 明文前加 32 个 `0x00` 字节，再 PKCS#7 pad 后 AES-CBC 加密
- 响应同样 AES-CBC 解密；从解出来的串里的 `result=` 开始解析 `&` 分隔的表单字段
- `place_id` 是十六进制字符串（页面会自动转成十进制店铺 ID）
- `gameDay` / `authDateTime` 由 `utc_time` + `client_timezone` 换算

## 响应字段

`result=1` 表示成功。常见返回字段：`place_id`、`name`、`nickname`、`region0`、`region_name0`、`country`、`setting`、`utc_time`、`client_timezone`、`res_ver`、`token`、`uri1`、`uri2` 等。  
`result=-2` 一般表示该编号不存在 / 未登记；`result=-3` 通常与版本参数不匹配有关。

## 截图 / 示例?

页面会显示：

```
clientId=<你的机台编号> result=1 gameDay=YYYY-MM-DD
utc_time=...   fetchedAt=...
client_timezone=+0800 authDateTime=...
placeIdRaw=.... placeId=... placeName=...
regionId=... regionName=...
country=... setting=... res_ver=... token=...
uri1=...
```

## 免责声明

本项目仅供学习与查询公开机台配置使用。请仅使用你有权查询的机台编号，并遵守相关服务条款与当地法律。不要在此仓库提交真实机台编号、服务器地址、密钥、账号或成绩数据；`.env`、探测输出与抓包文件默认都被 `.gitignore` 排除。
