"""公告 PDF 下载：服务端流式代理上游文件，并给出规范的文件名。

前端不能直连上游下载有三个原因：上游 CDN 是跨域的，``download`` 属性对跨域
资源无效；直接暴露上游地址会丢掉文件名控制；批量下载需要打包。这里统一处理。

安全约束：接口只接受 ``art_code``（公告编号）与 ``code``（股票代码），
完整的上游 URL 完全由服务端拼接，不接受任何用户传入的 URL，杜绝 SSRF。
"""
from __future__ import annotations

import io
import logging
import re
import zipfile
from typing import Any, AsyncIterator

import httpx
from fastapi.responses import StreamingResponse

from ..core.config import settings

logger = logging.getLogger(__name__)

PDF_HOST = "https://pdf.dfcfw.com"
ART_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
CODE_RE = re.compile(r"^\d{6}$")
MAX_BATCH = 60
# Windows 不允许的文件名字符 + 控制字符
_ILLEGAL = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def clean_filename(title: str, fallback: str = "公告") -> str:
    """把公告标题清洗成安全、可读的文件名（不含扩展名）。"""
    name = _ILLEGAL.sub("_", (title or "").strip())
    name = re.sub(r"\s+", " ", name).strip(" ._")
    if not name:
        name = fallback
    # 兼容 Windows 设备名
    if name.split(".")[0].upper() in {
        "CON", "PRN", "AUX", "NUL",
        "COM1", "COM2", "COM3", "COM4", "COM5",
        "LPT1", "LPT2", "LPT3", "LPT4", "LPT5",
    }:
        name = "_" + name
    return name[:80]


def build_pdf_url(art_code: str) -> str:
    """由公告编号生成上游 PDF 地址。"""
    if not ART_CODE_RE.fullmatch(art_code or ""):
        raise ValueError("公告编号格式无效")
    return f"{PDF_HOST}/pdf/H2_{art_code}_1.pdf"


def _content_disposition(filename: str) -> str:
    """生成中文安全的内容 disposition（RFC 5987）。"""
    from urllib.parse import quote

    ascii_name = filename.encode("ascii", "ignore").decode() or "report"
    return (
        f"attachment; filename=\"{ascii_name}.pdf\"; "
        f"filename*=UTF-8''{quote(filename + '.pdf')}"
    )


async def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=10.0),
        headers={
            "User-Agent": settings.USER_AGENT,
            "Referer": "https://data.eastmoney.com/",
        },
        follow_redirects=True,
    )


async def fetch_pdf(art_code: str) -> tuple[bytes, str]:
    """下载单个 PDF，返回 (字节内容, 最终 URL)。"""
    url = build_pdf_url(art_code)
    async with await _client() as client:
        resp = await client.get(url)
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "")
        if "pdf" not in content_type.lower() and not resp.content.startswith(b"%PDF"):
            raise ValueError("上游返回的不是 PDF 文件")
        return resp.content, str(resp.url)


async def stream_pdf(art_code: str, filename: str) -> StreamingResponse:
    """返回一个流式下载响应。"""
    url = build_pdf_url(art_code)
    client = await _client()

    async def body() -> AsyncIterator[bytes]:
        try:
            async with client.stream("GET", url) as resp:
                resp.raise_for_status()
                async for chunk in resp.aiter_bytes(64 * 1024):
                    yield chunk
        finally:
            await client.aclose()

    return StreamingResponse(
        body(),
        media_type="application/pdf",
        headers={"Content-Disposition": _content_disposition(filename)},
    )


async def build_zip(items: list[dict[str, Any]]) -> bytes:
    """把多个公告打包成 zip。items: [{art_code, name}]。"""
    if len(items) > MAX_BATCH:
        raise ValueError(f"一次最多打包 {MAX_BATCH} 个文件")
    if not items:
        raise ValueError("没有可下载的文件")

    buffer = io.BytesIO()
    failed: list[str] = []
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in items:
            art_code = str(item.get("art_code") or "")
            label = clean_filename(str(item.get("name") or art_code), art_code)
            try:
                content, _ = await fetch_pdf(art_code)
                zf.writestr(label + ".pdf", content)
            except Exception as exc:  # noqa: BLE001 单个失败不影响其它文件
                logger.warning("打包 %s 失败：%s", art_code, exc)
                failed.append(label)
    if failed and len(failed) == len(items):
        raise ValueError("所有文件下载失败，请稍后重试")

    payload = buffer.getvalue()
    # 若有部分失败，在包内附一份说明
    if failed:
        with zipfile.ZipFile(io.BytesIO(payload)) as src:
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for info in src.infolist():
                    zf.writestr(info.filename, src.read(info.filename))
                zf.writestr(
                    "下载失败说明.txt",
                    "以下文件未能下载，请单独重试：\n" + "\n".join(failed),
                )
            payload = out.getvalue()
    return payload
