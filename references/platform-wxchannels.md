# 微信视频号 · 两种抓取方案（2026-12-04 更新）

> **🔴 本文件是视频号任务的唯一执行标准。** 微信 4.0 升级后，旧的 `wx_channels_download` 页面注入方案已彻底失效，免费全自动抓取已死。当前只有两条路：**方案 A（付费 DataXAPI，可下载视频+逐字稿）** 和 **方案 B（免费元宝，仅逐字稿）**。

---

## 0. 背景：为什么旧方法死了

微信 4.0 把「视频号视频清单」这一层从普通 HTTPS 改成了**私有加密协议（mmtls）**：

| 旧方法（已废弃） | 死因 |
|---|---|
| `wx_channels_download` 页面注入 hook `finderUserPage` | 微信 4.0 改了 LiteApp SDK，注入脚本匹配不到 API |
| MITM 抓包（SunnyNet 证书 + TUN） | 只能抓到 `finder.video.qq.com/stodownload` 的**加密视频文件**（头非 `ftyp`），解密密钥在 mmtls 清单里，抓不到 |
| 公开预览页 `channels.weixin.qq.com` | 无 WeixinJSBridge 时一个 API 都不发 |
| 读微信本地数据库 | `D:\xwechat_files\...\db_storage\message\*.db` 是加密 SQLite |

**结论**：免费 + 全自动 + 不碰微信 的路，微信已经在协议层面封死。

---

## 方案 A（付费 · 推荐）：DataXAPI 视频号转写 / 下载

**能拿到：视频逐字稿（全文 + 每句起止时间 + SRT）+ 可选下载视频文件。**

DataXAPI（dataxapi.com）是第三方数据接口，服务端完成视频号**解密 + 语音识别**，我们不用碰视频文件。

### A.1 价格（2026-12）

| 接口 | 作用 | 单价 |
|---|---|---|
| `users/videos/list` | 账号作品列表（15/页，翻页） | $0.02/次 |
| `videos/transcript/get` | **视频转文字逐字稿** | $0.02/次 + $0.0038/分钟 |
| `videos/media/get` | 视频下载（文件地址 + 解密方法） | $0.02/次 |
| `videos/get` | 视频详情（反查账号 ID） | $0.02/次 |

**一个博主（约 50 条、平均 1 分钟）全量转写 ≈ $1.5（¥10-14）**；再加下载约 ¥7。最低充值 $10（支付宝/银行卡，余额不过期）。

### A.2 一次性准备（用户做，约 3 分钟）

1. 打开 **https://dataxapi.com** 注册（邮箱即可，**不用绑卡**，有免费试用）
2. 登录后拿到 **API Key**（`dx_` 开头）
3. 充值 **$10**（控制台 → billing，支付宝/银行卡）
4. 把 API Key 交给 Agent

### A.3 跑流程（Agent 全自动）

用本 skill 脚本 `scripts/wx_dataxapi.py`：

```bash
python scripts/wx_dataxapi.py \
  --nickname "周亮" \                 # 搜索关键词（≤4 字最稳，见 A.4 坑）
  --project "D:/.../周亮视频扒取" \
  --since 2026-10-03 \                # 只抓该日期及之后
  --api-key "dx_..." \                # 或环境变量 DATAXAPI_API_KEY
  [--download]                        # 加这个才下载视频文件
```

脚本自动完成：找号 → 拉清单 → 时间过滤 → 逐条转写 → 生成逐字稿 MD + 总索引。

### A.4 关键坑（必读）

1. **不接受 sph 短号**：`sphdGinvWxnByj2` 这种「视频号 ID」不是接口要的；接口要 `v2_...@finder` 账号 ID。
2. **找号要用短关键词**：`users/search` / `videos/search` 对 **5 字以上的中文名会报 `upstream_failed`**（DataXAPI 搜索源的通病，连「品牌出海姐Rose」也报）。正确做法：用 ≤4 字短词（如「周亮」）做视频搜索 → 拿到 export 编号 → 用 `videos/get` 反查 `author.id`。脚本 `resolve_account()` 已内置此逻辑。
3. **接口超时给 ≥180 秒**：清单/转写接口较慢（30-90s/条），客户端超时别设太短。
4. **下载的视频是加密的**：`videos/media/get` 返回「文件地址 + 解密方法」，需按返回的解密方法处理才是可播放 MP4（解密算法可参考开源 `ltaoo/wx_channels_download` 的 decrypt 实现）。**如果只要逐字稿，用 `transcript/get` 就够，不用管解密**——服务端已解密。

### A.5 接口速查

```bash
KEY="dx_..."
# 视频搜索（找号）
curl -G "https://api.dataxapi.com/v1/wechat_channels/videos/search" \
  --data-urlencode "keyword=周亮" -H "Authorization: Bearer $KEY"
# 视频详情（反查 author.id）
curl -G "https://api.dataxapi.com/v1/wechat_channels/videos/get" \
  --data-urlencode "id=export/xxx" -H "Authorization: Bearer $KEY"
# 账号作品列表（翻页 cursor）
curl -G "https://api.dataxapi.com/v1/wechat_channels/users/videos/list" \
  --data-urlencode "id=v2_...@finder" -H "Authorization: Bearer $KEY"
# 视频转文字逐字稿
curl -G "https://api.dataxapi.com/v1/wechat_channels/videos/transcript/get" \
  --data-urlencode "id=<objectId>" -H "Authorization: Bearer $KEY"
```

---

## 方案 B（免费）：转发给元宝提取逐字稿

**只能拿到文字稿（口播文案/逐字稿），不能下载视频。**

原理：腾讯元宝（AI 助手）能识别视频号视频里的口播内容。用户把视频转发给元宝，元宝返回文字稿。这条适合「只要文字、不想花钱、能接受逐条手动」的场景。

### B.1 操作步骤（用户手动）

1. 在**微信**里打开目标博主的视频（PC 或手机都行）
2. 把视频**转发给元宝**（微信里的元宝小程序/公众号/好友），发一句「**提取这条视频的口播文案/逐字稿**」
3. 元宝返回文字稿后，**复制文字**贴给 Agent（一次贴几条都行）
4. Agent 按标准结构整理成逐字稿 MD

### B.2 局限

- **只能拿文字，不能下载视频文件**（二次剪辑需要视频时走方案 A）
- 逐条手动转发，慢；微信版元宝和网页版 yuanbao.tencent.com **不同步**，网页版读不到微信里的记录
- 元宝转写是 AI 整理稿，可能不如 DataXAPI 的逐字稿带时间轴/SRT 精确

---

## 两方案对比

| | 方案 A（DataXAPI 付费） | 方案 B（元宝免费） |
|---|---|---|
| 视频文件 | ✅ 可下载（需自行解密） | ❌ 不能下载 |
| 逐字稿 | ✅ 全文 + 每句时间 + SRT | ✅ 口播文案（无时间轴） |
| 自动化 | ✅ Agent 全自动 | ❌ 用户逐条手动转发 |
| 成本 | ~¥10-14/博主 | 0 |
| 是否碰微信 | 否 | 是（转发给元宝） |

**默认走方案 A**（自动、可下载、有精确时间轴）；用户明确不想花钱或只要文字时才走 B。

---

## 历史战绩（2026-12-04 实测）

| 博主 | 视频号 ID | 清单 | 结果 |
|---|---|---|---|
| 周亮聊品牌出海 | `sphdGinvWxnByj2` | 62 条 | 44 条（2026-10-03 后）DataXAPI 逐字稿 |

> 旧战绩（2026-09 通过已废弃的 wx_channels_download）：跨境卷王CC 115条/44实抓、人物榜LOOK 172条/5实抓——**该方案已随微信 4.0 失效**，仅供历史参考。
