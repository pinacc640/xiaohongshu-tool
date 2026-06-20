#!/usr/bin/env python3
"""
publish_to_xhs.py - 用 XiaohongshuSkills 发布笔记到小红书草稿箱

用法：
  python publish_to_xhs.py output/note_1
  python publish_to_xhs.py output --all
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

# 修复 Windows GBK 编码问题
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SKILLS_DIR = Path(__file__).parent / ".." / "XiaohongshuSkills"
PUBLISH_SCRIPT = SKILLS_DIR / "scripts" / "publish_pipeline.py"


def publish_one(note_dir: Path, dry_run: bool = False, preview: bool = False):
    """发布一篇笔记"""
    if not note_dir.is_dir():
        print(f"❌ 目录不存在: {note_dir}")
        return False

    meta_file = note_dir / "note.json"
    if not meta_file.exists():
        print(f"❌ 未找到 note.json: {note_dir}")
        return False

    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    title = meta.get("title", "")
    body = meta.get("body", "")
    tags = meta.get("tags", [])

    # 把所有图片路径收集起来
    images = []
    cover = note_dir / "cover.png"
    if cover.exists():
        images.append(str(cover.resolve()))
    for p in sorted(note_dir.glob("detail_*.png")):
        images.append(str(p.resolve()))

    if not images:
        print(f"❌ 未找到图片: {note_dir}")
        return False

    # 正文末尾加标签
    if tags:
        tag_str = " ".join(tags)
        body = body + "\n\n" + tag_str

    print(f"\n📝 {title}")
    print(f"   图片: {len(images)} 张")
    print(f"   正文: {len(body)} 字")

    if dry_run:
        print(f"   [DRY-RUN] 跳过")
        return True

    # 构建命令行
    cmd = [
        sys.executable, str(PUBLISH_SCRIPT),
        "--title", title,
        "--content", body,
    ]
    for img in images:
        cmd += ["--images", img]

    if preview:
        cmd.append("--preview")

    print(f"   发布中...")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=SKILLS_DIR,
                                encoding="utf-8", errors="replace", timeout=180)
    except subprocess.TimeoutExpired:
        print(f"   ❌ 超时（180秒）")
        return False
    except Exception as e:
        print(f"   ❌ 进程异常: {e}")
        return False

    stdout = result.stdout or ""
    stderr = result.stderr or ""

    for line in stdout.split("\n"):
        if any(k in line for k in ["ERROR", "error", "Error", "FILL_STATUS", "PUBLISHED", "READY", "FAIL",
                                     "content set", "Title set", "Images uploaded", "publish button"]):
            print(f"   {line.strip()}")

    if result.returncode == 0:
        print(f"   ✅ 发布成功" if not preview else "   ✅ 预览模式（请手动发布）")
        return True
    else:
        if "FILL_STATUS: READY_TO_PUBLISH" in stdout:
            print(f"   ⚠️ 表单已填充，但自动发布按钮未响应")
            print(f"   👉 请检查 Chrome 窗口，手动点发布")
            return True
        print(f"   ❌ 失败")
        for line in stderr.split("\n")[-5:]:
            if line.strip():
                print(f"      {line.strip()}")
        return False


def main():
    parser = argparse.ArgumentParser(description="发布笔记到小红书")
    parser.add_argument("target", help="笔记目录 或 output 目录")
    parser.add_argument("--all", "-a", action="store_true", help="发布 target 下所有笔记")
    parser.add_argument("--dry-run", "-n", action="store_true", help="仅预览")
    parser.add_argument("--preview", "-p", action="store_true", help="预览模式：填充但不自动发布")
    args = parser.parse_args()

    target = Path(args.target).resolve()
    if not target.exists():
        print(f"❌ 路径不存在: {target}")
        sys.exit(1)

    if args.all or (target.is_dir() and not target.name.startswith("note_")):
        note_dirs = sorted([d for d in target.iterdir() if d.is_dir() and d.name.startswith("note_")])
    else:
        note_dirs = [target]

    if not note_dirs:
        print("未找到笔记目录")
        sys.exit(1)

    print(f"共 {len(note_dirs)} 篇笔记")

    success = 0
    for nd in note_dirs:
        if publish_one(nd, dry_run=args.dry_run, preview=args.preview):
            success += 1

    print(f"\n{'='*40}")
    print(f"完成: {success}/{len(note_dirs)}")
    print(f"检查: https://creator.xiaohongshu.com/publish/publish?source=official")


if __name__ == "__main__":
    main()
