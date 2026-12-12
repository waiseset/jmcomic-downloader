"""v1.2.0 端到端验证：真实下载（单话 + 多话）→ 检查目录结构 / 记录 / 只看未下载数据。

用法：python tools/test_v12.py
"""
import json
import os
import queue
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import jm_gui as G

LOG = []
STATES = []


def log(s):
    LOG.append(f"[{time.strftime('%H:%M:%S')}] {s}")
    print(s, flush=True)


def cred():
    p = os.path.join(ROOT, "selftest_cred.json")
    with open(p, encoding="utf-8") as f:
        d = json.load(f)
    return d.get("username") or d.get("user"), d.get("password") or d.get("pwd")


def pump(q, stop):
    while True:
        try:
            kind, payload = q.get(timeout=0.4)
        except queue.Empty:
            if stop.is_set():
                return
            continue
        if kind == "log":
            if any(k in str(payload) for k in ("下载完成", "本章", "失败", "HTTP")):
                log("  " + str(payload)[:200])
        elif kind == "dl_tick":
            log(f"  tick images={payload[0]} elapsed={payload[1]:.1f}s")
        elif kind == "dl_album":
            STATES.append(payload[3])
            log(f"  album {payload}")
        elif kind == "dl_record":
            log(f"  record {payload.get('id')} chapters={payload.get('chapters')} images={payload.get('images')} dir={payload.get('dir')}")
        elif kind == "dl_done":
            log(f"  DONE ok={payload[0]} fail={payload[1]} skip={payload[2]} images={payload[3]} {payload[4]:.1f}s")


def run(targets, out_dir):
    user, pwd = cred()
    cfg = G.default_config()
    cfg["out_dir"] = out_dir
    q = queue.Queue()
    stop = threading.Event()
    th = threading.Thread(target=G.run_download_batch,
                          args=(user, pwd, out_dir, targets, cfg, q, stop), daemon=True)
    th.start()
    stop_watch = threading.Event()
    pump_th = threading.Thread(target=pump, args=(q, stop_watch), daemon=True)
    pump_th.start()
    th.join()
    stop_watch.set()
    pump_th.join(timeout=2)
    return q


def main():
    out = os.path.join(os.path.dirname(HERE), "v12_check")
    if os.path.isdir(out) and not os.environ.get("KEEP"):
        import shutil
        shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out, exist_ok=True)

    # 记录文件重定向到工作室，避免污染真实配置
    G.RECORDS_FILE = os.path.join(out, "records.json")

    # 1) 单话：1493059（14 张）
    log("=== 单话 1493059 ===")
    run([("1493059", "交尾的邀请 是老师留的作业")], out)
    # 2) 多话：601875（2 话，81 张）
    log("=== 多话 601875 ===")
    run([("601875", "多话测试")], out)

    ok = True
    entries = sorted(os.listdir(out))
    log(f"输出根目录：{entries}")
    recs = G.load_records()
    log(f"记录：{json.dumps(recs, ensure_ascii=False)[:600]}")

    def check_single(aid):
        nonlocal ok
        rec = recs.get(aid)
        if not rec:
            log(f"FAIL 记录缺少 {aid}")
            ok = False
            return
        d = rec["dir"]
        imgs = [x for x in os.listdir(d) if x.lower().endswith((".png", ".jpg", ".webp"))]
        log(f"单话目录 {d} → {len(imgs)} 张，chapters={rec['chapters']}")
        if rec["chapters"] != 1 or len(imgs) < 10:
            log("FAIL 单话结构或图片数不对")
            ok = False

    def check_multi(aid):
        nonlocal ok
        rec = recs.get(aid)
        if not rec:
            log(f"FAIL 记录缺少 {aid}")
            ok = False
            return
        d = rec["dir"]
        kids = [x for x in os.listdir(d) if os.path.isdir(os.path.join(d, x))]
        log(f"多话目录 {d} → 子目录 {kids}，chapters={rec['chapters']} images={rec['images']}")
        if rec["chapters"] < 2 or sorted(kids) != ["第1话", "第2话"]:
            log("FAIL 多话结构不对")
            ok = False
        for k in kids:
            n = G.count_images(os.path.join(d, k))
            log(f"  {k}: {n} 张")

    check_single("1493059")
    check_multi("601875")

    # 3) 再次下载应全部跳过（记录命中）
    log("=== 重复下载应跳过 ===")
    STATES.clear()
    run([("1493059", "x"), ("601875", "y")], out)
    log(f"  第二次状态：{STATES}")
    if set(STATES) != {"skip"}:
        log("FAIL 重复下载没有全部跳过")
        ok = False

    # 4) 导出/导入往返
    exp = os.path.join(out, "export.json")
    with open(exp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "items": recs}, f, ensure_ascii=False)
    log(f"导出测试文件 {exp} 大小 {os.path.getsize(exp)}")
    G.RECORDS_FILE = os.path.join(out, "records_import.json")
    with open(exp, encoding="utf-8") as f:
        items = json.load(f)["items"]
    for k, r in items.items():
        G.add_record(r["id"], r.get("title", ""), r.get("dir", ""), r.get("chapters", 0), r.get("images", 0), "u", "import")
    back = G.load_records()
    log(f"导入后记录数 {len(back)}（原 {len(recs)}）")
    if set(back) != set(items):
        log("FAIL 导入不完整")
        ok = False

    log("RESULT: " + ("OK" if ok else "FAIL"))
    with open(os.path.join(HERE, "test_v12.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(LOG))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
