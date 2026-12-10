"""Search Google Lens for AliExpress products and build a live image-only gallery.

Run from the repository root:
    python -m demo.code.google_lens_aliexpress /path/to/product-photo.jpg

The image is always uploaded together with q="AliExpress". Only verified
AliExpress product pages are added to the gallery. Each accepted image links
to its product page; the URL is never printed as visible gallery text.
"""

import argparse
import asyncio
import html
import re
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from PicImageSearch import GoogleLens, Network

from demo.code.config import GOOGLE_COOKIES, PROXIES, logger


def unwrap_result_url(url: str) -> str:
    """Unwrap common Google redirect URLs without changing direct URLs."""
    candidate = url.strip()
    for _ in range(2):
        parsed = urlparse(candidate)
        query = parse_qs(parsed.query)
        redirected = next(
            (query[key][0] for key in ("url", "q", "adurl") if query.get(key)),
            None,
        )
        if redirected:
            candidate = unquote(redirected)
            continue
        break
    if candidate.startswith("//"):
        candidate = f"https:{candidate}"
    return candidate


def is_aliexpress_product_url(url: str) -> bool:
    """Accept AliExpress item detail URLs, not search/category/store pages."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme in {"http", "https"}
        and (host == "aliexpress.com" or host.endswith(".aliexpress.com"))
        and bool(re.search(r"/(?:item|i)/[^/?#]+", parsed.path, re.IGNORECASE))
    )


async def verify_product(client, candidate_url: str) -> str | None:
    """Resolve a candidate and verify that it still opens an AliExpress item page."""
    candidate_url = unwrap_result_url(candidate_url)
    if not is_aliexpress_product_url(candidate_url):
        return None

    try:
        async with client.stream(
            "GET",
            candidate_url,
            headers={"Range": "bytes=0-65535"},
            follow_redirects=True,
        ) as response:
            final_url = str(response.url)
            if response.status_code not in {200, 206}:
                return None
            if not is_aliexpress_product_url(final_url):
                return None

            content_type = response.headers.get("content-type", "").lower()
            if "html" not in content_type:
                return None

            sample = bytearray()
            async for chunk in response.aiter_bytes():
                sample.extend(chunk[: 65536 - len(sample)])
                if len(sample) >= 65536:
                    break

        page_sample = sample.decode("utf-8", errors="ignore").lower()
        blocked_markers = (
            "_____tmd_____",
            "punish",
            "captcha",
            "verify you are human",
            "access denied",
        )
        if any(marker in page_sample for marker in blocked_markers):
            return None
        return final_url
    except Exception as error:
        logger.debug(f"Could not verify candidate {candidate_url}: {error}")
        return None


def write_gallery(
    output: Path,
    products: list[dict[str, str]],
    *,
    finished: bool,
    checked: int,
    total: int,
) -> None:
    """Atomically refresh the local gallery after every accepted product."""
    cards = []
    for product in products:
        image_url = html.escape(product["image"], quote=True)
        product_url = html.escape(product["url"], quote=True)
        title = html.escape(product["title"] or "AliExpress product", quote=True)
        cards.append(
            f'<a class="product" href="{product_url}" target="_blank" '
            f'rel="noopener noreferrer" aria-label="{title}">'
            f'<img src="{image_url}" alt="{title}" loading="lazy"></a>'
        )

    if finished:
        status = f"Search finished · {len(products)} products found · {checked}/{total} checked"
    else:
        status = f"Checking results · {len(products)} products found · {checked}/{total} checked"

    empty = '<p class="empty">Waiting for the first verified AliExpress product…</p>'
    document = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="2">
<title>AliExpress image results</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;padding:16px;background:#f5f5f5;
font-family:Arial,sans-serif;color:#222}}header{{position:sticky;top:0;background:#f5f5f5;
padding:8px 0 14px;z-index:1}}h2{{font-size:18px;margin:0 0 6px}}#status{{font-size:13px;color:#666}}
.gallery{{display:grid;grid-template-columns:repeat(auto-fill,minmax(145px,1fr));gap:10px}}
.product{{display:block;background:white;border-radius:10px;overflow:hidden;aspect-ratio:1}}
.product img{{width:100%;height:100%;object-fit:contain;display:block}}
.empty{{color:#777;font-size:14px}}
</style>
</head>
<body>
<header><h2>AliExpress products</h2><div id="status">{html.escape(status)}</div></header>
<main class="gallery">{''.join(cards) if cards else empty}</main>
</body>
</html>"""
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    temporary.write_text(document, encoding="utf-8")
    temporary.replace(output)


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Find AliExpress products with Google Lens and show verified images."
    )
    parser.add_argument("image", type=Path, help="Path to a clear product photo")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("aliexpress_results.html"),
        help="Live HTML gallery path (default: ./aliexpress_results.html)",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="Do not open the live gallery in a browser",
    )
    args = parser.parse_args()

    if not args.image.is_file():
        parser.error(f"Image file does not exist: {args.image}")

    output = args.output.resolve()
    products: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    write_gallery(output, products, finished=False, checked=0, total=0)
    if not args.no_open:
        webbrowser.open(output.as_uri())

    async with Network(proxies=PROXIES, cookies=GOOGLE_COOKIES) as client:
        engine = GoogleLens(
            client=client,
            search_type="products",
            q="AliExpress",
        )
        response = await engine.search(file=args.image.resolve())

        total = len(response.raw)
        logger.info(f"Google Lens returned {total} product candidates")

        for index, item in enumerate(response.raw, start=1):
            candidate_url = unwrap_result_url(item.url)
            if not is_aliexpress_product_url(candidate_url):
                logger.info(f"Skipping non-AliExpress result {index}/{total}")
                continue

            verified_url = await verify_product(client, candidate_url)
            if not verified_url or verified_url in seen_urls:
                logger.info(f"Rejected or duplicate result {index}/{total}")
                continue

            image_url = (item.thumbnail or "").strip()
            if not image_url.startswith(("https://", "http://")):
                logger.info(f"Skipping result without a usable image {index}/{total}")
                continue

            seen_urls.add(verified_url)
            products.append(
                {
                    "url": verified_url,
                    "image": image_url,
                    "title": item.title or "AliExpress product",
                }
            )
            write_gallery(output, products, finished=False, checked=index, total=total)
            logger.info(f"Accepted AliExpress product {len(products)} (result {index}/{total})")

        write_gallery(output, products, finished=True, checked=total, total=total)

    logger.info(f"Gallery saved to: {output}")
    logger.info(f"Verified AliExpress products: {len(products)}")


if __name__ == "__main__":
    asyncio.run(main())
