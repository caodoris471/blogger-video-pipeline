# -*- coding: utf-8 -*-
"""
============================================================================
微信视频号 · DataXAPI 批量转写 / 下载（付费方案，微信 4.0 后唯一可自动跑通的路径）
============================================================================
用法（唯一入口）：

    <python> wx_dataxapi.py \
        --nickname "周亮" \              # 搜索关键词（≤4 字最稳，见下方「关键坑」）
        --project "D:/.../周亮视频扒取" \
        --since 2026-10-03 \             # 只抓这天及之后（含当天），可省略=全部
        [--finder-id "v2_...@finder"] \  # 已知账号 ID 时直接传，跳过搜索
        [--download] \                   # 同时下载视频文件（默认只转写）
        [--api-key "dx_..."]             # 也可用环境变量 DATAXAPI_API_KEY

背景：微信 4.0 把「视频号视频清单」改成私有加密协议（mmtls），旧的
      wx_channels_download 页面注入方案已彻底失效，免费全自动抓取已死。
      DataXAPI 在服务端完成解密 + 识别，本脚本只需串起「找号 → 拉清单 → 转写 → MD」。

价格（2026-12）：转写 $0.02/次 + $0.0038/分钟；下载 $0.02/次；清单 $0.02/页。
      注册 dataxapi.com（邮箱，免绑卡），最低充值 $10。
============================================================================
"""
import argparse
import datetime
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

API = "https://api.dataxapi.com/v1/wechat_channels"
TIMEOUT = 180  # 清单/转写接口较慢，必须 ≥30s


def log(m=""):
    print(m, flush=True)


def get(path, params, key):
    q = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"{API}{path}?{q}", headers={"Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.load(r)


def safe(name, limit=48):
    n = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", (name or "").strip())
    n = re.sub(r"\s+", " ", n).strip(" .")
    return n[:limit] or "untitled"


def title_of(text):
    t = (text or "").strip().split("#")[0]      # 标题 = 第一个 # 之前
    return re.sub(r"\s+", " ", t).strip() or "无标题"


def fmt_ts(sec):
    h, r = divmod(int(sec), 3600)
    m, s = divmod(r, 60)
    return f"[{h:02d}:{m:02d}:{s:02d}]"


# ---------------------------------------------------------------- 找号
def resolve_account(nickname, finder_id, key):
    if finder_id:
        log(f"  使用账号 ID：{finder_id[:50]}...")
        return finder_id
    log(f"  按昵称「{nickname}」搜索账号...")
    # 1) 视频搜索：短关键词最稳，长中文名会报 upstream_failed
    d = get("/videos/search", {"keyword": nickname}, key)
    items = d.get("data", {}).get("items", [])
    if not items:
        log("  ❌ 视频搜索无结果，换更短的关键词（≤4 字）再试")
        return None
    # 2) 打印候选作者，取第一条视频反查账号 ID
    seen = {}
    for it in items:
        a = it.get("author", {}).get("name")
        if a and a not in seen:
            seen[a] = it["id"]
    log(f"  候选作者：{list(seen.keys())[:10]}")
    # 取第一条（通常是目标），用 videos/get 反查 author.id
    first_export = items[0]["id"]
    det = get("/videos/get", {"id": first_export}, key)
    au = det.get("data", {}).get("item", det.get("data", {})).get("author", {})
    fid = au.get("id")
    if not fid:
        log("  ❌ 未能从视频反查到账号 ID")
        return None
    log(f"  ✅ 账号 ID：{fid}")
    log("  ⚠️ 若搜出多个同名/相似作者，请用 --finder-id 直接指定，或用更精确关键词")
    return fid


# ---------------------------------------------------------------- 拉清单
def list_videos(finder_id, key):
    log("  拉取全部视频清单（翻页）...")
    all_items, cursor, page = [], None, 0
    while True:
        page += 1
        params = {"id": finder_id}
        if cursor:
            params["cursor"] = cursor
        try:
            d = get("/users/videos/list", params, key)
        except Exception as e:
            log(f"    第{page}页失败: {e}")
            break
        items = d.get("data", {}).get("items", [])
        pg = d.get("page", {})
        cursor, has_more = pg.get("next_cursor"), pg.get("has_more")
        all_items.extend(items)
        log(f"    第{page}页: +{len(items)}（累计 {len(all_items)}）")
        if not items or not has_more or not cursor or page >= 20:
            break
    return all_items


# ---------------------------------------------------------------- 转写
def transcribe(vid, key):
    for attempt in range(3):
        try:
            r = get("/videos/transcript/get", {"id": vid}, key)
            item = r.get("data", {}).get("item", r.get("data", {}))
            if item.get("status") == "done" and item.get("text"):
                return item
            time.sleep(4)
        except Exception:
            time.sleep(6)
    return None


def download_video(vid, key):
    """下载视频文件地址（返回解密说明；解密算法另见 ltaoo/wx_channels_download 源码）。"""
    try:
        r = get("/videos/media/get", {"id": vid}, key)
        return r.get("data", {})
    except Exception as e:
        log(f"    下载接口失败: {e}")
        return None


# ---------------------------------------------------------------- 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nickname", help="搜索关键词（≤4 字最稳）")
    ap.add_argument("--finder-id", help="视频号账号 ID（v2_...@finder）")
    ap.add_argument("--project", required=True, help="项目根目录")
    ap.add_argument("--since", default="", help="只抓该日期(YYYY-MM-DD)及之后")
    ap.add_argument("--api-key", default=os.environ.get("DATAXAPI_API_KEY", ""))
    ap.add_argument("--download", action="store_true", help="同时下载视频文件")
    ap.add_argument("--limit", type=int, default=0, help="最多转写 N 条（0=全部）")
    a = ap.parse_args()

    if not a.api_key:
        log("❌ 需要 DataXAPI Key：--api-key dx_... 或环境变量 DATAXAPI_API_KEY")
        return 1
    if not a.nickname and not a.finder_id:
        log("❌ --nickname 或 --finder-id 至少传一个")
        return 1

    BASE = a.project
    list_file = os.path.join(BASE, "01-视频清单", "account_videos.json")
    srt_dir = os.path.join(BASE, "02-Whisper转写", "转写结果")
    video_dir = os.path.join(BASE, "02-Whisper转写", "视频源文件")
    md_dir = os.path.join(BASE, "03-逐字稿MD")
    for d in (os.path.dirname(list_file), srt_dir, video_dir, md_dir):
        os.makedirs(d, exist_ok=True)

    log(f"🚀 视频号 DataXAPI 流水线 · 项目: {BASE}")

    # 1 找号
    fid = resolve_account(a.nickname, a.finder_id, a.api_key)
    if not fid:
        return 1

    # 2 拉清单
    if os.path.exists(list_file):
        vids = json.load(open(list_file, encoding="utf-8")).get("videos", [])
        log(f"  ⏭ 复用已有清单 {len(vids)} 条")
    else:
        vids = list_videos(fid, a.api_key)
        json.dump({"username": fid, "total": len(vids), "videos": vids},
                  open(list_file, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        log(f"  ✅ 清单 {len(vids)} 条 → {list_file}")

    # 3 时间过滤
    if a.since:
        before = len(vids)
        vids = [v for v in vids if (v.get("published_at") or "") >= f"{a.since}T00:00:00Z"]
        log(f"  时间过滤 {a.since} 之后：{before} → {len(vids)} 条")

    # 4 按发布时间倒序编号
    vids = sorted(vids, key=lambda v: v.get("published_at", ""), reverse=True)
    if a.limit > 0:
        vids = vids[:a.limit]

    # 5 转写 + 下载
    rows = []
    for i, v in enumerate(vids, 1):
        vid, title = v["id"], safe(title_of(v.get("text")))
        fn = f"{i:03d}-{title}"
        tj = os.path.join(srt_dir, f"{fn}.json")
        if os.path.exists(tj):
            item = json.load(open(tj, encoding="utf-8"))
            log(f"[{i}/{len(vids)}] ⏭ 已有转写 {fn}")
        else:
            item = transcribe(vid, a.api_key)
            if not item:
                log(f"[{i}/{len(vids)}] ❌ 转写失败 {fn}")
                continue
            json.dump({"vid": vid, "title": v.get("text", ""),
                       "published_at": v.get("published_at"), "metrics": v.get("metrics"),
                       "duration": item.get("duration"), "text": item.get("text"),
                       "segments": item.get("segments", [])},
                      open(tj, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            log(f"[{i}/{len(vids)}] ✅ 转写 {fn} ({item.get('duration', 0):.0f}s)")

        if a.download:
            mp4 = os.path.join(video_dir, f"{fn}.mp4")
            if not os.path.exists(mp4):
                info = download_video(vid, a.api_key)
                log(f"[{i}/{len(vids)}] 下载信息: {json.dumps(info, ensure_ascii=False)[:200] if info else '无'}")
                # 注：DataXAPI 返回「文件地址 + 解密方法」，解密后才是可播放 mp4。
                # 需要真正落盘时，用返回的地址下载 + 按返回的解密方法处理（参考开源 wx_channels_download 的 decrypt 实现）。
        rows.append((fn, v, item))
        time.sleep(1)

    # 6 生成逐字稿 MD + 索引
    idx_rows = []
    for fn, v, item in rows:
        title = title_of(v.get("text"))
        pub = (v.get("published_at") or "")[:10]
        m = v.get("metrics") or {}
        segs = item.get("segments") or []
        lines = [f"> {fmt_ts(s.get('start', 0))} {s.get('text', '')}" for s in segs]
        if not lines and item.get("text"):
            lines = [f"> {item['text']}"]
        md = f"""# {title}

> **视频号**：周亮聊品牌出海（示例，请按实际 --nickname 修改）
> **发布时间**：{pub}
> **点赞数**：{m.get('likes') or '—'} ｜ **评论**：{m.get('comments') or '—'} ｜ **转发**：{m.get('shares') or '—'}
> **视频时长**：{item.get('duration') or '—'} 秒
> **转写来源**：DataXAPI（视频号逐字稿，服务端识别）

---

## 🎯 核心观点（1 句话）

{title}

## 📝 逐字稿

{chr(10).join(lines)}

## 🔗 我的行动

- [ ] 看完后立刻能做的 1 件事
- [ ] 3 天内可以验证的事
"""
        open(os.path.join(md_dir, f"{fn}.md"), "w", encoding="utf-8").write(md)
        idx_rows.append((pub, title, item.get("duration", 0), len(segs), m.get("likes") or 0))

    idx_rows.sort(reverse=True)
    L = [f"# 视频号 · 逐字稿总索引", "",
         f"> **{len(idx_rows)} 条** · DataXAPI 转写", "",
         "| # | 日期 | 时长 | 段数 | 点赞 | 标题 |", "|---:|---|---:|---:|---:|---|"]
    for i, (pub, title, dur, seg, likes) in enumerate(idx_rows, 1):
        L.append(f"| {i} | {pub} | {dur}s | {seg} | {likes} | {title.replace('|','/')[:40]} |")
    open(os.path.join(BASE, "01-视频清单", "逐字稿总索引.md"), "w", encoding="utf-8").write("\n".join(L))

    log("\n✅ 完成")
    log(f"   转写: {len(rows)} 条 → {md_dir}")
    log(f"   索引: {len(idx_rows)} 条 → 01-视频清单/逐字稿总索引.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
