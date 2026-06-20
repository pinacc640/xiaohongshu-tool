#!/usr/bin/env python3
"""
chatgpt2api_client.py - 本地 chatgpt2api 图像生成客户端

两种用法：
  1. 作为模块导入（供 web_app.py / main.py 调用）
  2. 独立 CLI 运行

独立 CLI：
  python chatgpt2api_client.py --prompt "一只漂浮在太空里的猫" --output cover.png
  python chatgpt2api_client.py --prompt "赛博朋克风格" --input input_images/cat.png --output edit.png

环境变量（可覆盖 config.py 默认值）：
  CHATGPT2API_BASE_URL
  CHATGPT2API_API_KEY
"""

import argparse
import base64
import io
import json
import os
import sys
import time
from pathlib import Path
from typing import Tuple, Optional

# ---------- 默认配置（会被 config.py 或环境变量覆盖） ----------
DEFAULT_BASE_URL = "http://localhost:3000/v1"
DEFAULT_API_KEY = "chatgpt2api"
DEFAULT_MODEL = "gpt-image-2"
REQUEST_TIMEOUT = 300  # 秒（图片生成可能较慢）

# 尝试从 config.py 读取配置（如果存在）
try:
    from config import (
        CHATGPT2API_BASE_URL,
        CHATGPT2API_API_KEY,
        CHATGPT2API_MODEL,
        CHATGPT2API_TEXT_MODEL,
    )
except (ImportError, ModuleNotFoundError):
    CHATGPT2API_BASE_URL = os.environ.get("CHATGPT2API_BASE_URL", DEFAULT_BASE_URL)
    CHATGPT2API_API_KEY = os.environ.get("CHATGPT2API_API_KEY", DEFAULT_API_KEY)
    CHATGPT2API_MODEL = os.environ.get("CHATGPT2API_MODEL", DEFAULT_MODEL)
    CHATGPT2API_TEXT_MODEL = os.environ.get("CHATGPT2API_TEXT_MODEL", "gpt-5-3-mini")

# 支持的输入图片格式
SUPPORTED_INPUT_EXT = {".png", ".jpg", ".jpeg", ".webp"}


# ================================================================
#  核心 API 调用
# ================================================================

def generate_from_prompt(
    prompt: str,
    n: int = 1,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    timeout: int | None = None,
) -> list[bytes]:
    """
    文生图：调用 /v1/images/generations

    Args:
        prompt: 图像描述提示词
        n: 生成张数（后端限制 1-4）
        model: 模型名（默认 gpt-image-2）
        base_url: API 地址
        api_key: API 密钥
        timeout: 超时秒数

    Returns:
        list[bytes] - 每张图的 PNG 字节数据

    Raises:
        RuntimeError: API 调用失败时
    """
    url = f"{(base_url or CHATGPT2API_BASE_URL).rstrip('/')}/images/generations"
    api_key = api_key or CHATGPT2API_API_KEY
    model = model or CHATGPT2API_MODEL

    payload = {
        "model": model,
        "prompt": prompt,
        "n": min(n, 4),
        "response_format": "b64_json",
    }

    return _call_api(url, api_key, payload, timeout)


def edit_image(
    image_data: bytes,
    prompt: str,
    image_filename: str = "input.png",
    n: int = 1,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    timeout: int | None = None,
) -> list[bytes]:
    """
    图生图：调用 /v1/images/edits（对上传的图片进行修改）

    Args:
        image_data: 原始图片的字节数据
        prompt: 修改描述
        image_filename: 上传时的文件名（影响 MIME 类型判定）
        n: 生成张数
        其余同 generate_from_prompt

    Returns:
        list[bytes]
    """
    url = f"{(base_url or CHATGPT2API_BASE_URL).rstrip('/')}/images/edits"
    api_key = api_key or CHATGPT2API_API_KEY
    model = model or CHATGPT2API_MODEL

    # 根据扩展名推断 MIME
    ext = Path(image_filename).suffix.lower()
    mime_map = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
    mime = mime_map.get(ext, "image/png")

    return _call_api_multipart(url, api_key, model, prompt, image_data, image_filename, mime, n, timeout)


def _call_api(
    url: str, api_key: str, payload: dict, timeout: int | None = None,
    max_retries: int = 3,
) -> list[bytes]:
    """JSON POST 调用，自动重试（账号额度用完换号）"""
    try:
        import requests
    except ImportError:
        raise RuntimeError("需要安装 requests 库：pip install requests")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    last_error = None
    for attempt in range(max_retries):
        try:
            resp = requests.post(url, headers=headers, json=payload,
                                 timeout=timeout or REQUEST_TIMEOUT)
        except requests.exceptions.ConnectionError as e:
            raise RuntimeError(f"无法连接到 {url}: {e}") from e
        except requests.exceptions.Timeout as e:
            msg = f"请求超时（{timeout or REQUEST_TIMEOUT}秒）"
            if attempt < max_retries - 1:
                print(f"[chatgpt2api] ⚠️ {msg}，换号重试 ({attempt+2}/{max_retries})...")
                time.sleep(3)
                last_error = msg
                continue
            raise RuntimeError(msg) from e
        except Exception as e:
            raise RuntimeError(f"请求失败: {e}") from e

        if resp.status_code == 200:
            return _extract_images(resp.json())

        # 提取失败账号，通知服务端移除后重试
        fail_email = ""
        try:
            err = resp.json()
            fail_email = err.get("error", {}).get("account_email", "")
        except Exception:
            pass

        need_retry = (
            resp.status_code in (400, 402, 429, 502) or  # 额度/违规/限流
            (resp.status_code == 500 and fail_email)      # 有具体账号的500错误
        )

        if need_retry and attempt < max_retries - 1:
            reason = {400: "内容违规", 402: "额度用完", 429: "频率限制",
                      500: "服务错误", 502: "网关错误"}.get(resp.status_code, f"HTTP {resp.status_code}")
            print(f"[chatgpt2api] ⚠️ 账号 {fail_email or '?'} {reason}，换号重试 ({attempt+2}/{max_retries})...")
            if fail_email:
                try:
                    requests.post("http://localhost:3000/api/accounts/delete",
                        headers={"Authorization": "Bearer chatgpt2api", "Content-Type": "application/json"},
                        json={"email": fail_email}, timeout=5)
                    print(f"   已移除失败账号: {fail_email}")
                except Exception:
                    pass
            time.sleep(3)
            last_error = resp.text[:300]
            continue

        raise RuntimeError(f"API 返回 HTTP {resp.status_code}: {resp.text[:300]}")

    raise RuntimeError(last_error or f"重试 {max_retries} 次后仍然失败")


def _call_api_multipart(
    url: str,
    api_key: str,
    model: str,
    prompt: str,
    image_data: bytes,
    image_filename: str,
    mime: str,
    n: int,
    timeout: int | None = None,
) -> list[bytes]:
    """Multipart POST 调用（用于 edits）"""
    try:
        import requests
    except ImportError:
        raise RuntimeError("需要安装 requests 库：pip install requests")

    headers = {"Authorization": f"Bearer {api_key}"}

    try:
        resp = requests.post(
            url,
            headers=headers,
            data={
                "model": model,
                "prompt": prompt,
                "n": str(n),
                "response_format": "b64_json",
            },
            files={"image": (image_filename, image_data, mime)},
            timeout=timeout or REQUEST_TIMEOUT,
        )
    except requests.exceptions.ConnectionError as e:
        raise RuntimeError(
            f"无法连接到 {url}\n"
            f"  请确认 chatgpt2api Docker 容器正在运行：docker ps\n"
            f"  底层错误: {e}"
        ) from e
    except Exception as e:
        raise RuntimeError(f"请求失败: {e}") from e

    if resp.status_code != 200:
        detail = resp.text[:300]
        raise RuntimeError(f"API 返回 HTTP {resp.status_code}: {detail}")

    return _extract_images(resp.json())


def _extract_images(response_json: dict) -> list[bytes]:
    """从 API 响应中提取所有图片的 base64 数据并解码"""
    data_items = response_json.get("data", [])
    if not data_items:
        raise RuntimeError("API 返回的 data 为空")

    results = []
    for item in data_items:
        b64 = item.get("b64_json")
        if not b64:
            continue
        results.append(base64.b64decode(b64))

    if not results:
        raise RuntimeError("API 返回数据中无有效 b64_json 字段")

    return results


# ================================================================
#  文本生成（供文案生成使用）
# ================================================================

def generate_text(
    system_prompt: str,
    user_prompt: str,
    uploaded_files: list | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    temperature: float = 0.8,
    timeout: int = 120,
) -> str:
    """
    通过本地 chatgpt2api（OpenAI 兼容接口）生成文本。

    Args:
        system_prompt: 系统提示词
        user_prompt: 用户提示词
        uploaded_files: Streamlit UploadedFile 列表（可选，转为图片发送）
        model: 模型名（默认 auto）
        base_url: API 地址
        api_key: API 密钥
        temperature: 温度
        timeout: 超时秒数

    Returns:
        响应文本
    """
    import urllib.request
    import urllib.error
    import json as _json

    base_url = (base_url or CHATGPT2API_BASE_URL).rstrip("/")
    api_key = api_key or CHATGPT2API_API_KEY
    model = model or CHATGPT2API_TEXT_MODEL

    # 构造消息
    messages = [{"role": "system", "content": system_prompt}]

    # 用户消息：文本 + 可选图片
    user_content: list = [{"type": "text", "text": user_prompt}]

    if uploaded_files:
        for f in uploaded_files:
            f.seek(0)
            img_b64 = base64.b64encode(f.read()).decode("utf-8")
            mime = getattr(f, "type", None) or "image/png"
            user_content.append({
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{img_b64}"},
            })

    messages.append({"role": "user", "content": user_content})

    body = _json.dumps({
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }).encode("utf-8")

    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    resp = urllib.request.urlopen(req, timeout=timeout)
    data = _json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"] or ""


# ================================================================
#  高级接口（方便 xhs_tool 调用）
# ================================================================

def generate_cover(
    prompt: str,
    output_path: str | Path,
    n: int = 1,
    **kwargs,
) -> Path | None:
    """
    生成一张封面图并保存到文件。

    Args:
        prompt: 图像描述
        output_path: 输出路径（如 "cover.png"）
        n: 尝试生成几张，取第一张
        **kwargs: 传给 generate_from_prompt 的其他参数

    Returns:
        成功 → Path(output_path)，失败 → None
    """
    try:
        images = generate_from_prompt(prompt, n=n, **kwargs)
        if not images:
            return None
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(images[0])
        return out
    except Exception as e:
        print(f"[chatgpt2api] 封面生成失败: {e}")
        return None


def check_api_health(base_url: str | None = None, api_key: str | None = None) -> Tuple[bool, str]:
    """
    检查 chatgpt2api 服务是否可用。

    Returns:
        (ok: bool, message: str)
    """
    base_url = (base_url or CHATGPT2API_BASE_URL).rstrip("/")
    api_key = api_key or CHATGPT2API_API_KEY

    try:
        import requests
        resp = requests.get(
            f"{base_url}/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=10,
        )
        if resp.status_code == 200:
            models = [m["id"] for m in resp.json().get("data", [])]
            return True, f"API 正常，可用模型: {', '.join(models[:5])}..."
        else:
            return False, f"HTTP {resp.status_code}: {resp.text[:100]}"
    except Exception as e:
        return False, str(e)


# ================================================================
#  独立 CLI
# ================================================================

def main():
    parser = argparse.ArgumentParser(
        description="chatgpt2api 图像生成客户端 — 独立模式",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  # 文生图\n"
            "  python chatgpt2api_client.py -p \"太空猫\" -o cover.png\n\n"
            "  # 图生图（编辑）\n"
            "  python chatgpt2api_client.py -p \"赛博朋克\" -i photo.jpg -o edited.png\n\n"
            "  # 生成多张\n"
            "  python chatgpt2api_client.py -p \"水彩风格\" -n 2 -o output.png\n\n"
            "  # 仅检查服务状态\n"
            "  python chatgpt2api_client.py --health\n"
        ),
    )
    parser.add_argument("--prompt", "-p", help="图像提示词")
    parser.add_argument("--input", "-i", help="输入图片路径（图生图模式）")
    parser.add_argument("--output", "-o", default="output.png", help="输出路径（默认 output.png）")
    parser.add_argument("--n", type=int, default=1, help="生成张数（1-4）")
    parser.add_argument("--model", default=None, help=f"模型（默认 {DEFAULT_MODEL}）")
    parser.add_argument("--health", action="store_true", help="检查 API 服务状态")
    parser.add_argument("--base-url", default=None, help=f"API 地址（默认 {DEFAULT_BASE_URL}）")
    parser.add_argument("--api-key", default=None, help="API 密钥")

    args = parser.parse_args()

    # --health 模式
    if args.health:
        ok, msg = check_api_health(args.base_url, args.api_key)
        print(f"{'✅' if ok else '❌'} {msg}")
        sys.exit(0 if ok else 1)

    if not args.prompt:
        parser.print_help()
        print("\n错误: --prompt 是必填参数（除非使用 --health）")
        sys.exit(1)

    # ---- 调用 ----
    try:
        if args.input:
            # 图生图模式
            input_path = Path(args.input)
            if not input_path.exists():
                print(f"❌ 输入图片不存在: {input_path}")
                sys.exit(1)
            img_bytes = input_path.read_bytes()

            print(f"📷 图生图: {input_path.name}")
            print(f"   prompt: {args.prompt}")
            print(f"   生成 {args.n} 张...")

            images = edit_image(
                image_data=img_bytes,
                prompt=args.prompt,
                image_filename=input_path.name,
                n=args.n,
                model=args.model,
                base_url=args.base_url,
                api_key=args.api_key,
            )
        else:
            # 文生图模式
            print(f"🎨 文生图: {args.prompt}")
            print(f"   生成 {args.n} 张...")

            images = generate_from_prompt(
                prompt=args.prompt,
                n=args.n,
                model=args.model,
                base_url=args.base_url,
                api_key=args.api_key,
            )

        # 保存
        out_path = Path(args.output)
        if len(images) == 1:
            out_path.write_bytes(images[0])
            size_kb = len(images[0]) / 1024
            print(f"✅ 已保存: {out_path.resolve()} ({size_kb:.1f} KB)")
        else:
            for idx, img_data in enumerate(images):
                stem = out_path.stem
                ext = out_path.suffix or ".png"
                p = out_path.with_name(f"{stem}_{idx+1}{ext}")
                p.write_bytes(img_data)
                size_kb = len(img_data) / 1024
                print(f"✅ [{idx+1}] 已保存: {p.resolve()} ({size_kb:.1f} KB)")

    except RuntimeError as e:
        print(f"❌ {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
