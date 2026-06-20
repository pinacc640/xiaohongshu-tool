#!/usr/bin/env python3
"""
xhs_uploader.py - 自动上传笔记到小红书创作者平台（草稿箱）

用法：
  # 首次：登录（会打开浏览器扫码）
  python xhs_uploader.py --login

  # 上传指定笔记目录
  python xhs_uploader.py output/note_1

  # 上传 output/ 下所有笔记
  python xhs_uploader.py output --all

  # 仅查看会传什么，不执行
  python xhs_uploader.py output --all --dry-run

流程：
  1. 从 note_dir 读取 cover.png + detail_*.png + note.json
  2. 用 Playwright 打开 creator.xiaohongshu.com
  3. 自动填写标题/正文/标签、上传图片、存草稿
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

# 可用 playwright 时导入，否则提示安装
try:
    from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout
except ImportError:
    print("需要安装 Playwright: pip install playwright && playwright install chromium")
    sys.exit(1)

# ---------- 配置 ----------
CREATOR_URL = "https://creator.xiaohongshu.com"
COOKIES_FILE = Path(__file__).parent / ".xhs_cookies.json"

# Playwright 持久化用户目录（登录状态保存在这，不会被小红书踢）
PW_USER_DATA = Path(__file__).parent / ".xhs_profile"
UPLOAD_TIMEOUT = 60000  # 图片上传最长等待（毫秒）
ACTION_TIMEOUT = 30000  # 常规操作超时

# ---------- 路径 ----------
OUTPUT_DIR = Path(__file__).parent / "output"


# ================================================================
#  Cookie 管理
# ================================================================

def save_cookies(context):
    """保存浏览器 cookies 到本地文件"""
    cookies = context.cookies()
    COOKIES_FILE.write_text(json.dumps(cookies, ensure_ascii=False, indent=2))
    print(f"  ✅ Cookies 已保存 ({len(cookies)} 条)")


def load_cookies(context):
    """从本地文件加载 cookies"""
    if not COOKIES_FILE.exists():
        return False
    cookies = json.loads(COOKIES_FILE.read_text())
    if not cookies:
        return False
    context.add_cookies(cookies)
    print(f"  ✅ 已加载 Cookies ({len(cookies)} 条)")
    return True


# ================================================================
#  登录
# ================================================================

def do_login():
    """打开浏览器让用户手动登录（扫码），登录状态保存在本地配置目录"""
    print("\n📱 正在打开小红书创作者平台...")
    print("   请在 Edge 浏览器中扫码登录，只需这一次")
    print("   登录状态会保存在本地，之后无需重复登录\n")

    with sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            user_data_dir=str(PW_USER_DATA),
            headless=False,
            channel="msedge",
            viewport={"width": 1280, "height": 800},
        )
        page = context.new_page()

        page.goto(CREATOR_URL, wait_until="domcontentloaded", timeout=ACTION_TIMEOUT)
        page.wait_for_timeout(3000)

        try:
            page.wait_for_selector('[class*="publish" i], a[href*="publish"]', timeout=5000)
            print("  ✅ 检测到已有登录状态")
        except PwTimeout:
            print("  ⏳ 请扫码登录...（登录后页面自动跳转）")
            try:
                page.wait_for_selector('[class*="publish" i], a[href*="publish"]', timeout=300000)
                print("  ✅ 登录成功")
            except PwTimeout:
                print("  ❌ 登录超时（5分钟）")
                context.close()
                sys.exit(1)

        context.close()
        print("  ✅ 登录完成（状态保存在 .xhs_profile/），下次可直接上传\n")


# ================================================================
#  读取笔记数据
# ================================================================

def read_note(note_dir: Path):
    """读取一个笔记目录的内容，返回 (images, metadata)"""
    if not note_dir.is_dir():
        raise NotADirectoryError(f"目录不存在: {note_dir}")

    images = []
    # 封面图（小红书第一张图自动作为封面）
    cover = note_dir / "cover.png"
    if cover.exists():
        images.append(str(cover))
    else:
        print(f"  ⚠️ 未找到封面图: {cover}")

    # 详情图
    for p in sorted(note_dir.glob("detail_*.png")):
        images.append(str(p))

    if not images:
        raise FileNotFoundError(f"{note_dir} 中没有找到图片")

    # 元数据
    meta_file = note_dir / "note.json"
    if meta_file.exists():
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
    else:
        meta = {"title": "", "body": "", "tags": []}

    return images, meta


# ================================================================
#  上传单篇笔记到草稿
# ================================================================

def debug_page_structure(page):
    """打印页面关键元素结构，用于调试选择器"""
    print("\n  🔍 [DEBUG] 页面结构诊断:")
    inputs = page.locator('input[type="file"]')
    for i in range(inputs.count()):
        a = inputs.nth(i).get_attribute('accept') or ''
        c = inputs.nth(i).get_attribute('class') or ''
        print(f"    input[file][{i}]: accept={a[:50]} class={c[:40]}")
    for selector, desc in [
        ('[contenteditable="true"]', 'contenteditable'),
        ('input:not([type="file"])', 'input(非file)'),
        ('textarea', 'textarea'),
        ('[class*="title"] input, [class*="title"] [contenteditable]', 'title输入'),
        ('[class*="tag"] input, [class*="tag"] [contenteditable], [class*="topic"] input', 'tag输入'),
    ]:
        els = page.locator(selector)
        n = els.count()
        if n > 0:
            examples = [els.nth(i).inner_text(timeout=500)[:30] for i in range(min(n, 3))]
            print(f"    {desc}: {n}个 | 示例: {examples}")
    # 打印页面标题和 URL
    print(f"    URL: {page.url}")
    print(f"    Title: {page.title()[:60]}")


def upload_note(page, images, meta, index=1, total=1, dry_run=False, debug=False):
    """在已登录的页面上传一篇笔记，保存为草稿"""
    title = meta.get("title", "")
    body = meta.get("body", "")
    tags = meta.get("tags", [])

    print(f"\n📝 [{index}/{total}] {title or '(无标题)'}")
    print(f"     图片: {len(images)} 张")
    print(f"     正文: {len(body)} 字")
    print(f"     标签: {len(tags)} 个")

    if dry_run:
        print(f"     [DRY-RUN] 跳过上传")
        return True

    if debug:
        debug_page_structure(page)

    try:
        # ---- 1. 点"发布笔记" ----
        print(f"    正在打开发布页...")
        page.goto(f"{CREATOR_URL}/publish/publish?type=image_text", wait_until="domcontentloaded", timeout=ACTION_TIMEOUT)
        page.wait_for_timeout(2000)

        # ---- 2. 上传图片 ----
        print(f"    上传图片中...")

        # 用 Playwright 的文件选择器拦截机制（比直接找 input 更可靠）
        try:
            # 先找上传按钮/区域
            upload_trigger = page.locator('[class*="upload-btn"], [class*="upload-area"], [class*="add-photo"], [class*="image-add"], [data-testid*="upload"], section:has-text("上传")').first
            if not upload_trigger.is_visible():
                upload_trigger = page.locator('text=上传图文, text=点击上传, text=添加图片, text=上传图片').first

            with page.expect_file_chooser() as fc_info:
                upload_trigger.click(timeout=10000)
                page.wait_for_timeout(1000)

            file_chooser = fc_info.value
            file_chooser.set_files(images)
            print(f"    ✅ 已提交 {len(images)} 张图片")

        except Exception as e:
            # 兜底：直接找文件输入框
            print(f"    ⚠️ 按钮触发失败，尝试直接找文件输入框: {e}")
            try:
                for f in images:
                    page.locator('input[type="file"]').last.set_input_files(f)
                    page.wait_for_timeout(1500)
            except Exception as e2:
                print(f"    ❌ 上传失败: {e2}")
                raise

        # 等待上传完成
        try:
            page.wait_for_selector('[class*="thumbnail" i], img[class*="preview"], [class*="image-item"]', timeout=UPLOAD_TIMEOUT)
            page.wait_for_timeout(3000)
        except PwTimeout:
            print(f"    ⚠️ 图片上传状态检测超时，继续下一步")

        # ---- 3. 填写标题 ----
        if title:
            print(f"    填写标题...")
            title_input = page.locator('[placeholder*="标题"], [placeholder*="title"], [class*="title"] input, input[class*="title"]').first
            try:
                title_input.fill(title, timeout=5000)
            except Exception:
                try:
                    page.locator('[class*="title"]').first.fill(title)
                except Exception as e:
                    print(f"    ⚠️ 填写标题失败: {e}")

        # ---- 4. 填写正文 ----
        if body:
            print(f"    填写正文...")
            body_input = page.locator('[placeholder*="正文"], [placeholder*="body"], [class*="content"] div[contenteditable], [class*="text"] div[contenteditable]').first
            try:
                body_input.fill(body, timeout=5000)
            except Exception as e:
                print(f"    ⚠️ 填写正文失败: {e}")

        # ---- 5. 添加标签 ----
        if tags:
            print(f"    添加标签...")
            tag_input = page.locator('[placeholder*="标签"], [placeholder*="tag"], [class*="tag"] input').first
            for tag in tags:
                tag_clean = tag.lstrip("#")
                try:
                    tag_input.fill(tag_clean)
                    tag_input.press("Enter")
                    page.wait_for_timeout(500)
                except Exception as e:
                    print(f"    ⚠️ 添加标签 #{tag_clean} 失败: {e}")

        # ---- 6. 存草稿 ----
        print(f"    保存草稿...")
        draft_btn = page.locator('text=存草稿, [class*="draft"], button:has-text("草稿")').first
        try:
            draft_btn.click(timeout=5000)
            page.wait_for_timeout(3000)
            print(f"    ✅ 已保存到草稿箱")
        except Exception as e:
            print(f"    ⚠️ 点存草稿失败: {e}")
            # 尝试找其他保存按钮
            try:
                page.locator('button:has-text("保存"), [class*="save"]').first.click(timeout=3000)
                print(f"    ✅ 已保存")
            except Exception:
                # 截个图方便调试
                page.screenshot(path=str(Path(__file__).parent / "debug_upload.png"))
                print(f"    ⚠️ 未能保存，已截图 debug_upload.png，可能需手动操作")

        return True

    except Exception as e:
        print(f"    ❌ 上传失败: {e}")
        try:
            page.screenshot(path=str(Path(__file__).parent / f"debug_error_{index}.png"))
            print(f"      已截图 debug_error_{index}.png")
        except Exception:
            pass
        return False


# ================================================================
#  批量上传
# ================================================================

def upload_all(output_dir: Path, note_dirs: list[Path] = None, dry_run: bool = False, debug: bool = False):
    """上传多个笔记"""
    if note_dirs is None:
        # 自动扫描 output/note_*
        note_dirs = sorted([d for d in output_dir.iterdir() if d.is_dir() and d.name.startswith("note_")])

    if not note_dirs:
        print("未找到任何笔记目录（output/note_*）")
        return

    print(f"\n共找到 {len(note_dirs)} 篇笔记")
    for nd in note_dirs:
        try:
            images, meta = read_note(nd)
            print(f"  {nd.name}: {meta.get('title','?')[:30]}... ({len(images)} 张图)")
        except Exception as e:
            print(f"  {nd.name}: ❌ {e}")

    if dry_run:
        print("\n[DRY-RUN] 结束，未执行实际操作")
        return

    if not dry_run:
        confirm = input("\n是否上传以上笔记到草稿箱？(y/N): ")
        if confirm.lower() != "y":
            print("已取消")
            return

    print("\n🚀 开始上传到小红书创作者平台...")

    with sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            user_data_dir=str(PW_USER_DATA),
            headless=False,
            channel="msedge",
            viewport={"width": 1280, "height": 800},
        )
        page = context.new_page()

        page.goto(CREATOR_URL, wait_until="domcontentloaded", timeout=ACTION_TIMEOUT)
        page.wait_for_timeout(3000)
        try:
            page.wait_for_selector('[class*="publish" i], a[href*="publish"]', timeout=10000)
        except PwTimeout:
            print("❌ 登录已过期，请重新登录: python xhs_uploader.py --login")
            context.close()
            return

        success = 0
        for i, nd in enumerate(note_dirs, 1):
            try:
                images, meta = read_note(nd)
                ok = upload_note(page, images, meta, index=i, total=len(note_dirs), debug=debug)
                if ok:
                    success += 1
            except Exception as e:
                print(f"  ❌ [{i}/{len(note_dirs)}] 上传失败: {e}")

        context.close()
        print(f"\n{'='*40}")
        print(f"上传完成: {success}/{len(note_dirs)} 篇成功")
        print(f"请前往 https://creator.xiaohongshu.com/ 草稿箱查看")


# ================================================================
#  CLI
# ================================================================

def main():
    parser = argparse.ArgumentParser(description="上传笔记到小红书创作者平台草稿箱")
    parser.add_argument("target", nargs="?", default=None, help="笔记目录或 output 目录")
    parser.add_argument("--login", action="store_true", help="登录小红书（首次使用）")
    parser.add_argument("--all", "-a", action="store_true", help="上传 target 下所有笔记目录")
    parser.add_argument("--dry-run", "-n", action="store_true", help="仅预览不上传")
    parser.add_argument("--debug", "-d", action="store_true", help="调试模式：打印页面结构")

    args = parser.parse_args()

    if args.login:
        do_login()
        return

    if args.target:
        target = Path(args.target)
        if not target.exists():
            print(f"❌ 路径不存在: {target}")
            sys.exit(1)

        if args.all or target.is_dir():
            base_dir = target if target.is_dir() else OUTPUT_DIR
            if target.is_dir() and target.name.startswith("note_"):
                note_dirs = [target]
            else:
                note_dirs = sorted([d for d in base_dir.iterdir() if d.is_dir() and d.name.startswith("note_")])
            upload_all(OUTPUT_DIR, note_dirs, dry_run=args.dry_run, debug=args.debug)
        else:
            print("请指定一个笔记目录（如 output/note_1）或使用 --all")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
