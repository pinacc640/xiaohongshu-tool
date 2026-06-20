#!/usr/bin/env python3
"""
run_publish.py - 发布笔记到小红书，支持多账号多浏览器同时在线
"""
import subprocess, sys, json, time, os, socket
from pathlib import Path

SKILLS_DIR = Path(__file__).parent.parent / "XiaohongshuSkills"
OUTPUT_DIR = Path(__file__).parent / "output"
PUBLISH_SCRIPT = SKILLS_DIR / "scripts" / "publish_pipeline.py"

# 账号配置：每个账号用不同浏览器、不同端口
ACCOUNTS = {
    "default": {
        "exe": "msedge",
        "profile": str(Path(os.environ["LOCALAPPDATA"]) / "Google" / "Chrome" / "XiaohongshuProfiles" / "default"),
        "port": 9222,
    },
    "hao2": {
        "exe": "chrome",
        "profile": str(Path(os.environ["LOCALAPPDATA"]) / "Google" / "Chrome" / "XiaohongshuProfiles" / "hao2"),
        "port": 9223,
    },
    "hao3": {
        "exe": "chrome",
        "profile": str(Path(os.environ["LOCALAPPDATA"]) / "Google" / "Chrome" / "XiaohongshuProfiles" / "hao3"),
        "port": 9224,
    },
}

account_name = "default"
if len(sys.argv) > 1 and sys.argv[1] == "--account":
    account_name = sys.argv[2] if len(sys.argv) > 2 else "default"

cfg = ACCOUNTS.get(account_name, ACCOUNTS["default"])
print(f"📢 发布账号: {account_name} (端口 {cfg['port']})")

def is_port_open(port):
    with socket.socket() as s:
        s.settimeout(1)
        try:
            s.connect(("127.0.0.1", port))
            return True
        except:
            return False

# 浏览器启动
if not is_port_open(cfg["port"]):
    print(f"   启动浏览器...")
    exe = cfg["exe"]
    if exe == "chrome":
        exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        if not os.path.isfile(exe):
            exe = r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
    elif exe == "msedge":
        exe = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
        if not os.path.isfile(exe):
            exe = r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"
        if not os.path.isfile(exe):
            exe = "msedge"

    cmd = [
        exe,
        f"--remote-debugging-port={cfg['port']}",
        f"--user-data-dir={cfg['profile']}",
        "--no-first-run", "--no-default-browser-check",
        "--remote-allow-origins=*",
    ]
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        if is_port_open(cfg["port"]):
            break
        time.sleep(1)
    print(f"   浏览器已就绪")

# 处理所有笔记
notes = sorted([d for d in OUTPUT_DIR.iterdir() if d.is_dir() and d.name.startswith("note_")],
               key=lambda d: d.stat().st_mtime, reverse=True)
if not notes:
    print("没有笔记")
    sys.exit(0)

print(f"共 {len(notes)} 篇笔记 -> 账号: {account_name}")

for note in notes:
    meta_file = note / "note.json"
    if not meta_file.exists():
        print(f"  跳过 {note.name}: 无note.json")
        continue

    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    title = meta["title"][:20]  # 小红书标题限20字
    tags = " ".join(meta.get("tags", []))
    content = meta["body"] + "\n\n" + tags

    images = []
    cover = note / "cover.png"
    if cover.exists():
        images.append(str(cover.resolve()))
    images.extend(str(p.resolve()) for p in sorted(note.glob("detail_*.png")))

    print(f"\n📝 {title}")
    print(f"   图片: {len(images)} 张")

    cmd = [sys.executable, str(PUBLISH_SCRIPT), "--preview",
           "--account", account_name, "--port", str(cfg["port"]),
           "--title", title, "--content", content,
           "--images"] + images

    print(f"   发布中...")
    result = None
    for attempt in range(2):
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                                cwd=SKILLS_DIR, encoding="utf-8", errors="replace")
        if result.returncode == 0 or "FILL_STATUS: READY_TO_PUBLISH" in (result.stdout or ""):
            break
        if attempt < 1:
            print(f"   ⚠️ 重试...")
            time.sleep(3)

    for line in (result.stdout or "").split("\n"):
        if any(k in line for k in ["FILL_STATUS", "Title set", "Images uploaded",
                                     "Content set", "Uploading", "READY",
                                     "Login confirmed", "Done"]):
            print(f"   {line.strip()}")

    stdout = result.stdout or ""
    if "FILL_STATUS" in stdout or "Title set" in stdout:
        print(f"   ✅")
    elif result.returncode != 0:
        print(f"   ❌ 失败")

print(f"\n✅ 完成！去 {account_name} 的浏览器查看各页面，手动点发布")
input("\n按 Enter 关闭...")
