"""离线验证 finalize_album_dir / 记录 / 目录结构（不联网）。"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import jm_gui as G

LOG = []


def log(s):
    LOG.append(str(s))


def touch(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def main():
    root = tempfile.mkdtemp(prefix="jmlayout_")
    out = os.path.join(root, "out")
    staging = os.path.join(out, ".jm_staging")
    os.makedirs(staging, exist_ok=True)
    ok = True

    # 单话：<staging>/<aid>/1/*.png
    for i in range(1, 6):
        touch(os.path.join(staging, "132315", "1", f"{i:05d}.png"))
    info1 = G.finalize_album_dir(staging, out, "132315", "[ずみやお] 軟萌蘿莉小仙", "132315")
    log(f"single -> {info1}")
    files = sorted(os.listdir(out))
    log(f"out root: {files}")
    leaf = os.path.dirname(info1["dir"])
    single_dir = info1["dir"]
    imgs = sorted(x for x in os.listdir(single_dir) if x.lower().endswith(".png"))
    log(f"single dir contents: {sorted(os.listdir(single_dir))}")
    ok &= info1["chapters"] == 1 and info1["images"] == 5
    ok &= imgs == [f"{i:05d}.png" for i in range(1, 6)]
    ok &= os.path.isdir(os.path.join(out, G.safe_dirname("[ずみやお] 軟萌蘿莉小仙")))

    # 多话：<staging>/<aid>/1/*.png, /2/*.png
    for i in range(1, 4):
        touch(os.path.join(staging, "601875", "1", f"{i:05d}.png"))
        touch(os.path.join(staging, "601875", "2", f"{i:05d}.png"))
    info2 = G.finalize_album_dir(staging, out, "601875", "多话测试漫画", "601875")
    log(f"multi -> {info2}")
    kids = sorted(x for x in os.listdir(info2["dir"]) if x.startswith("第"))
    log(f"multi dir children: {sorted(os.listdir(info2['dir']))}")
    ok &= info2["chapters"] == 2 and info2["images"] == 6
    ok &= kids == ["第1话", "第2话"]
    ok &= sorted(os.listdir(os.path.join(info2["dir"], "第1话"))) == ["00001.png", "00002.png", "00003.png"]
    ok &= sorted(os.listdir(os.path.join(info2["dir"], "第2话"))) == ["00001.png", "00002.png", "00003.png"]
    ok &= not os.path.exists(os.path.join(staging, "601875"))

    # 同名冲突：另一个相册同名 → 追加 [aid]
    touch(os.path.join(staging, "999999", "1", "00001.png"))
    info3 = G.finalize_album_dir(staging, out, "999999", "多话测试漫画", "999999")
    log(f"conflict -> {info3}")
    ok &= os.path.basename(info3["dir"]) == "多话测试漫画 [999999]"

    # 记录读写
    G.RECORDS_FILE = os.path.join(root, "records_test.json")
    G.add_record("132315", "单话样例", info1["dir"], info1["chapters"], info1["images"], "u", "test")
    G.add_record("601875", "多话样例", info2["dir"], info2["chapters"], info2["images"], "u", "test")
    recs = G.load_records()
    log(f"records keys: {list(recs)}")
    ok &= set(recs) == {"132315", "601875"}
    ok &= recs["601875"]["chapters"] == 2
    recs2 = G.remove_records(["132315"])
    log(f"after remove: {list(recs2)}")
    ok &= list(recs2) == ["601875"]
    # 坏文件容错
    with open(G.RECORDS_FILE, "w", encoding="utf-8") as f:
        f.write("{not json")
    ok &= G.load_records() == {}
    G.save_records({"1": {"id": "1"}})
    ok &= G.load_records().get("1", {}).get("id") == "1"

    log(f"RESULT: {'OK' if ok else 'FAIL'}")
    shutil.rmtree(root, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    code = main()
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_layout.log"),
              "w", encoding="utf-8") as f:
        f.write("\n".join(LOG))
    sys.exit(code)
