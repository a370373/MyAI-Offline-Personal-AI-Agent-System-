import ipaddress
import socket
import requests

from urllib.parse import (
    urlparse,
    urljoin,
    parse_qs,
    unquote
)
from bs4 import BeautifulSoup


# ==========================================
# Web Access Tool v2.0
# Search + Fetch
# ==========================================

USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 10; Mobile) "
    "AppleWebKit/537.36 Chrome/131.0.0.0 Mobile Safari/537.36"
)

TIMEOUT = 15
MAX_BYTES = 2 * 1024 * 1024
MAX_CONTENT_LENGTH = 12000
MAX_REDIRECTS = 5


def _validate_url(url):
    """Validate HTTP/HTTPS URL and reject private network targets."""

    try:
        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            raise ValueError("只允許 HTTP/HTTPS 網址")

        if not parsed.hostname:
            raise ValueError("無效的網址")

        if parsed.username or parsed.password:
            raise ValueError("不允許包含帳號密碼的網址")

        hostname = parsed.hostname

        if hostname.lower() == "localhost":
            raise ValueError("不允許存取 localhost")

        addresses = socket.getaddrinfo(
            hostname,
            parsed.port or (443 if parsed.scheme == "https" else 80),
            type=socket.SOCK_STREAM
        )

        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])

            if not ip.is_global:
                raise ValueError("不允許存取私人或非公開 IP")

        return url

    except ValueError:
        raise

    except Exception as e:
        raise ValueError(f"網址驗證失敗：{e}")


def _fetch_response(url):
    """Fetch URL with redirect and size limits."""

    headers = {"User-Agent": USER_AGENT}

    for _ in range(MAX_REDIRECTS + 1):

        _validate_url(url)

        response = requests.get(
            url,
            headers=headers,
            timeout=TIMEOUT,
            stream=True,
            allow_redirects=False
        )

        if response.is_redirect:
            location = response.headers.get("Location")
            response.close()

            if not location:
                raise ValueError("重新導向缺少 Location")

            url = urljoin(url, location)
            continue

        response.raise_for_status()

        content_type = response.headers.get(
            "Content-Type", ""
        ).lower()

        if not any(x in content_type for x in (
            "text/html",
            "text/plain",
            "application/json",
            "application/xml",
            "text/xml"
        )):
            response.close()
            raise ValueError(f"不支援的內容類型：{content_type}")

        chunks = []
        total = 0

        try:
            for chunk in response.iter_content(8192):
                if not chunk:
                    continue

                total += len(chunk)

                if total > MAX_BYTES:
                    raise ValueError("網頁內容超過大小限制")

                chunks.append(chunk)

            body = b"".join(chunks)

            return response, body, content_type

        except Exception:
            response.close()
            raise

    raise ValueError("重新導向次數超過限制")


def fetch(url):
    """Read a webpage and extract useful text."""

    try:
        response, body, content_type = _fetch_response(url)

        encoding = response.encoding or "utf-8"
        html = body.decode(encoding, errors="replace")

        if "html" in content_type:
            soup = BeautifulSoup(html, "html.parser")

            for tag in soup([
                "script",
                "style",
                "noscript",
                "svg",
                "iframe",
                "nav",
                "footer",
                "header",
                "form"
            ]):
                tag.decompose()

            title = (
                soup.title.get_text(strip=True)
                if soup.title else ""
            )

            content = soup.get_text(" ", strip=True)

        else:
            title = ""
            content = html

        content = content[:MAX_CONTENT_LENGTH]

        response.close()

        return {
            "success": True,
            "mode": "fetch",
            "url": response.url,
            "title": title,
            "content": content
        }

    except Exception as e:
        return {
            "success": False,
            "mode": "fetch",
            "url": url,
            "error": str(e)
        }


def search(keyword, max_results=5):
    """Search the web using DuckDuckGo HTML."""

    try:
        max_results = max(1, min(int(max_results), 10))

        response = requests.get(
            "https://html.duckduckgo.com/html/",
            params={"q": keyword},
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT
        )

        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")

        results = []

        for item in soup.select(".result"):

            link = item.select_one("a.result__a")

            if not link:
                continue

            title = link.get_text(" ", strip=True)
            url = link.get("href", "")

            if "uddg=" in url:
                parsed = urlparse(url)
                target = parse_qs(parsed.query).get("uddg")

                if target:
                    url = unquote(target[0])

            snippet_element = item.select_one(
                ".result__snippet"
            )

            snippet = (
                snippet_element.get_text(" ", strip=True)
                if snippet_element else ""
            )

            results.append({
                "title": title,
                "url": url,
                "snippet": snippet
            })

            if len(results) >= max_results:
                break

        return {
            "success": True,
            "mode": "search",
            "keyword": keyword,
            "count": len(results),
            "results": results,
            "content": "\n".join(
                f"{i + 1}. {r['title']}\n"
                f"URL: {r['url']}\n"
                f"{r['snippet']}"
                for i, r in enumerate(results)
            ),
            "warning": (
                "沒有解析到搜尋結果，可能受到搜尋頁面限制。"
                if not results else None
            )
        }

    except Exception as e:
        return {
            "success": False,
            "mode": "search",
            "keyword": keyword,
            "count": 0,
            "results": [],
            "content": "",
            "error": str(e)
        }


def run(query="", max_results=5):
    """Automatically select Search or Fetch mode."""

    query = str(query).strip()

    if not query:
        return {
            "success": False,
            "error": "請提供搜尋文字或網址"
        }

    if query.lower().startswith(("http://", "https://")):
        return fetch(query)

    return search(query, max_results)


# Backward compatibility
def search_or_fetch(query="", max_results=5):
    return run(query, max_results)
