import logging
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

from app.connectors.base import RawComment

logger = logging.getLogger(__name__)


class HabrClient:
    BASE_URL = "https://habr.com/kek/v2"
    RSS_URL = "https://habr.com/ru/rss/articles/"
    SUPPORTED_IMAGE_MIME_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})

    def __init__(self, timeout: float = 15.0):
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "*/*",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
        }
        self.timeout = timeout

    @staticmethod
    def clean_html(raw_html: str | None) -> str:
        if not raw_html:
            return ""
        text = BeautifulSoup(raw_html, "html.parser").get_text(" ", strip=True)
        text = re.sub(r"\s+", " ", text).strip()
        # Убираем хвосты "Читать далее"
        if text.endswith("Читать далее"):
            text = text[:-12].strip()
        return text

    async def get_articles_page(
        self,
        page: int = 1,
        sort: str = "date",
    ) -> dict[str, Any]:
        """Получение списка свежих статей."""
        url = f"{self.BASE_URL}/articles"
        params = {"page": page, "sort": sort}

        try:
            async with httpx.AsyncClient(headers=self.headers, timeout=self.timeout) as client:
                response = await client.get(url, params=params)
                if response.status_code == 200:
                    return response.json()
                logger.warning("Habr article list API returned HTTP %s", response.status_code)
        except Exception:
            logger.warning("Habr article list API failed; trying RSS", exc_info=True)

        if page == 1:
            return await self._fetch_from_rss()
        return {"articleIds": [], "articleRefs": {}}

    async def _fetch_from_rss(self) -> dict[str, Any]:
        """Резервный сбор через официальный RSS-канал."""
        async with httpx.AsyncClient(headers=self.headers, timeout=self.timeout) as client:
            resp = await client.get(self.RSS_URL)
            resp.raise_for_status()
            rss_text = resp.text

        root = ET.fromstring(rss_text)
        channel = root.find("channel")
        if channel is None:
            raise ValueError("Habr RSS has no channel element")

        article_ids = []
        article_refs = {}

        for item in channel.findall("item"):
            link = item.findtext("link", "").strip()
            id_match = re.search(r"/articles/(\d+)/", link) or re.search(r"/post/(\d+)/", link)
            if not id_match:
                continue
            art_id = id_match.group(1)

            title = item.findtext("title", "Без названия").strip()
            description = item.findtext("description", "").strip()

            creator = (
                item.findtext("{http://purl.org/dc/elements/1.1/}creator")
                or item.findtext("author")
                or "Unknown"
            ).strip()

            pub_date_str = item.findtext("pubDate", "")
            try:
                dt = parsedate_to_datetime(pub_date_str)
                iso_date = dt.isoformat()
            except Exception:
                iso_date = datetime.now(UTC).isoformat()

            categories = [c.text.strip() for c in item.findall("category") if c.text]

            article_ids.append(art_id)
            article_refs[art_id] = {
                "id": art_id,
                "titleHtml": title,
                "textHtml": description,
                "author": {"alias": creator},
                "timePublished": iso_date,
                "hubs": [{"title": c} for c in categories[:3]],
                "tags": [{"titleHtml": c} for c in categories[3:]] if len(categories) > 3 else [],
                "statistics": {"score": 0},
                "readingTime": 5,
            }

        return {
            "articleIds": article_ids,
            "articleRefs": article_refs,
        }

    async def get_full_article_html(self, article_id: str) -> str:
        """Загрузка сырого HTML полной статьи через API или со страницы публикации."""
        url = f"{self.BASE_URL}/articles/{article_id}"
        try:
            async with httpx.AsyncClient(headers=self.headers, timeout=self.timeout) as client:
                res = await client.get(url)
                if res.status_code == 200:
                    text_html = res.json().get("textHtml")
                    if isinstance(text_html, str) and text_html:
                        return text_html
        except Exception:
            logger.warning("Habr full article API failed for %s", article_id, exc_info=True)

        page_url = f"https://habr.com/ru/articles/{article_id}/"
        try:
            async with httpx.AsyncClient(
                headers=self.headers, timeout=self.timeout, follow_redirects=True
            ) as client:
                res = await client.get(page_url)
                if res.status_code == 200:
                    article = BeautifulSoup(res.text, "html.parser").select_one(
                        "#post-content-body, .article-formatted-body"
                    )
                    if article:
                        return str(article)
        except Exception:
            logger.warning("Habr article page failed for %s", article_id, exc_info=True)

        return ""

    async def get_full_article_content(self, article_id: str) -> str:
        """Загрузка полного текста статьи со страницы публикации."""
        raw_html = await self.get_full_article_html(article_id)
        return self.clean_html(raw_html) if raw_html else ""

    get_full_article_html._is_default_habr_html = True  # type: ignore[attr-defined]
    get_full_article_content._is_default_habr_content = True  # type: ignore[attr-defined]

    @staticmethod
    def _normalize_image_url(url: str | None) -> str | None:
        if not url or not isinstance(url, str):
            return None
        cleaned = url.strip()
        if not cleaned:
            return None
        if cleaned.startswith("//") and len(cleaned) > 2 and cleaned[2] != "/":
            cleaned = f"https:{cleaned}"
        parsed = urlsplit(cleaned)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return None
        return cleaned

    @classmethod
    def _pick_srcset_url(cls, srcset: str | None) -> str | None:
        if not srcset or not isinstance(srcset, str):
            return None
        best_url: str | None = None
        best_score = -1.0
        pos = 0
        length = len(srcset)

        while pos < length:
            while pos < length and (srcset[pos].isspace() or srcset[pos] == ","):
                pos += 1
            if pos >= length:
                break

            url_start = pos
            while pos < length and not srcset[pos].isspace():
                pos += 1
            raw_url = srcset[url_start:pos]

            descriptor = ""
            if raw_url.endswith(","):
                raw_url = raw_url.rstrip(",")
            else:
                while pos < length and srcset[pos].isspace():
                    pos += 1
                desc_start = pos
                in_parens = False
                while pos < length:
                    ch = srcset[pos]
                    if ch == "," and not in_parens:
                        break
                    if ch == "(":
                        in_parens = True
                    elif ch == ")":
                        in_parens = False
                    pos += 1
                descriptor = srcset[desc_start:pos].strip()
                if pos < length and srcset[pos] == ",":
                    pos += 1

            normalized = cls._normalize_image_url(raw_url)
            if normalized is None:
                continue

            score = 0.0
            desc_token = descriptor.split()[0].lower() if descriptor else ""
            if desc_token.endswith(("w", "x")):
                try:
                    score = float(desc_token[:-1])
                except ValueError:
                    score = 0.0
            if best_url is None or score > best_score:
                best_url = normalized
                best_score = score
        return best_url

    @classmethod
    def _extract_img_url(cls, img: Any) -> str | None:
        return (
            cls._normalize_image_url(img.get("data-src"))
            or cls._normalize_image_url(img.get("src"))
            or cls._pick_srcset_url(img.get("srcset") or img.get("data-srcset"))
        )

    @classmethod
    def _extract_picture_url(cls, picture: Any) -> str | None:
        for source in picture.find_all("source"):
            raw_type = source.get("type")
            if isinstance(raw_type, str) and raw_type.strip():
                mime = raw_type.split(";", 1)[0].strip().lower()
                if mime not in cls.SUPPORTED_IMAGE_MIME_TYPES:
                    continue
            candidate = cls._pick_srcset_url(source.get("srcset") or source.get("data-srcset"))
            if candidate:
                return candidate
        img = picture.find("img")
        if img is not None:
            return cls._extract_img_url(img)
        return None

    @classmethod
    def extract_image_urls(
        cls,
        article_ref: dict[str, Any] | None = None,
        raw_html: str | None = None,
    ) -> list[str]:
        """Извлекает URL изображений из сохранённого image_urls, leadData и HTML статьи."""
        urls: list[str] = []
        seen: set[str] = set()

        def _add(url: str | None) -> None:
            normalized = cls._normalize_image_url(url)
            if normalized and normalized not in seen:
                seen.add(normalized)
                urls.append(normalized)

        html_candidates: list[Any] = []
        if isinstance(article_ref, dict):
            saved_urls = article_ref.get("image_urls")
            if isinstance(saved_urls, list):
                for saved_url in saved_urls:
                    _add(saved_url)
            lead = article_ref.get("leadData")
            if isinstance(lead, dict):
                _add(lead.get("imageUrl"))
                html_candidates.append(lead.get("textHtml"))
            html_candidates.append(article_ref.get("textHtml"))
        html_candidates.append(raw_html)

        for html_block in html_candidates:
            if not html_block or not isinstance(html_block, str):
                continue
            soup = BeautifulSoup(html_block, "html.parser")
            for tag in soup.find_all(["picture", "img"]):
                if tag.name == "picture":
                    _add(cls._extract_picture_url(tag))
                    continue
                if tag.find_parent("picture") is not None:
                    continue
                _add(cls._extract_img_url(tag))

        return urls

    async def get_article_comments(self, article_id: str) -> list[RawComment]:
        """Загружает публичные комментарии статьи через Habr kek/v2 API."""
        url = f"{self.BASE_URL}/articles/{article_id}/comments"
        try:
            async with httpx.AsyncClient(headers=self.headers, timeout=self.timeout) as client:
                resp = await client.get(url)
                if resp.status_code != 200:
                    return []
                payload = resp.json()
        except Exception:
            logger.warning("Habr comments API failed for %s", article_id, exc_info=True)
            return []

        raw_comments = payload.get("comments")
        if not isinstance(raw_comments, dict):
            return []

        depth_cache: dict[str, int] = {}

        def _depth(cid: str) -> int:
            if cid in depth_cache:
                return depth_cache[cid]
            node = raw_comments.get(cid)
            if not isinstance(node, dict):
                return 0
            parent_id = node.get("parentId")
            if not parent_id or str(parent_id) not in raw_comments:
                depth_cache[cid] = 0
                return 0
            d = _depth(str(parent_id)) + 1
            depth_cache[cid] = d
            return d

        results: list[RawComment] = []
        for cid, node in raw_comments.items():
            if not isinstance(node, dict):
                continue
            body = self.clean_html(node.get("message"))
            if not body:
                continue
            parent_id = node.get("parentId")
            author_obj = node.get("author")
            author_label = (
                author_obj.get("alias")
                if isinstance(author_obj, dict) and author_obj.get("alias")
                else None
            )
            score_val = node.get("score")
            score = int(score_val) if isinstance(score_val, (int, float)) else None
            published_at: datetime | None = None
            raw_time = node.get("timePublished")
            if isinstance(raw_time, str) and raw_time:
                try:
                    published_at = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
                except ValueError:
                    published_at = None

            results.append(
                RawComment(
                    external_id=str(cid),
                    parent_external_id=str(parent_id) if parent_id else None,
                    reply_depth=_depth(str(cid)),
                    author_label=author_label,
                    body_text=body,
                    score=score,
                    published_at=published_at,
                )
            )
        return results
