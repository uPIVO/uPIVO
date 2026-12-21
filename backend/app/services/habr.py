"""Store Habr articles in the shared source/feed item tables."""

import asyncio
import logging
from datetime import UTC

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.connectors.habr.client import HabrClient
from app.models.enums import SourceType
from app.models.feed_item import FeedItem
from app.models.source import Source
from app.schemas.habr import HabrArticlePayload, HabrSyncResponse
from app.services.source_parsing import is_supported_habr_rss_url

logger = logging.getLogger(__name__)


class HabrService:
    def __init__(self, db: Session, client: HabrClient | None = None):
        self.db = db
        self.client = client or HabrClient()

    def _resolve_full_article_fetcher(self):
        get_html = getattr(self.client, "get_full_article_html", None)
        if callable(get_html):
            if isinstance(self.client, HabrClient):
                html_overridden = not getattr(get_html, "_is_default_habr_html", False)
                content_overridden = not getattr(
                    self.client.get_full_article_content, "_is_default_habr_content", False
                )
                if content_overridden and not html_overridden:
                    return self.client.get_full_article_content, False
            return get_html, True
        return self.client.get_full_article_content, False

    async def sync_publications(
        self,
        pages: int = 1,
        sort: str = "date",
        limit: int | None = None,
        *,
        source_id: int | None = None,
        rss_url: str | None = None,
    ) -> HabrSyncResponse:
        """Собрать статьи Habr, сохраняя каждую страницу отдельно.

        Каталог источника коммитится до сетевых вызовов, читающая транзакция
        завершается до загрузки полных текстов, а страница коммитится сразу
        после сохранения: сбой следующей страницы не уничтожает уже сохранённое
        и не держит транзакцию открытой во время HTTP.

        Если переданы ``source_id`` и ``rss_url``, сбор идёт напрямую из указанной
        канонической RSS-ленты без обращения к ``/kek/v2/articles`` и без изменения
        общего источника ``habr:articles``.
        """
        if limit is not None and limit < 1:
            raise ValueError("limit must be >= 1")
        if (source_id is None) != (rss_url is None):
            raise ValueError("source_id and rss_url must be provided together")
        if rss_url is not None and not is_supported_habr_rss_url(rss_url):
            raise ValueError("Unsupported Habr RSS URL")

        use_rss_feed = rss_url is not None
        if source_id is None:
            source_id = self.db.scalar(
                insert(Source)
                .values(
                    type=SourceType.HABR,
                    name="Habr",
                    canonical_url=HabrClient.RSS_URL,
                    external_id="habr:articles",
                )
                .on_conflict_do_update(
                    index_elements=[Source.external_id],
                    index_where=Source.type == SourceType.HABR,
                    set_={"canonical_url": HabrClient.RSS_URL},
                )
                .returning(Source.id)
            )
            # Источник фиксируется до первой сетевой операции.
            self.db.commit()

        fetched = saved = skipped = 0
        seen: set[str] = set()
        remaining = limit
        total_pages = 1 if use_rss_feed else pages
        for page in range(1, total_pages + 1):
            if remaining == 0:
                break
            if use_rss_feed and rss_url is not None:
                data = await self.client.fetch_rss_feed(rss_url, limit=limit)
            else:
                data = await self.client.get_articles_page(page=page, sort=sort)
            article_ids = [str(article_id) for article_id in data.get("articleIds", [])]
            if remaining is not None:
                article_ids = article_ids[:remaining]
            if not article_ids:
                break
            fetched += len(article_ids)
            if remaining is not None:
                remaining -= len(article_ids)
            existing = set(
                self.db.scalars(
                    select(FeedItem.external_id).where(
                        FeedItem.source_id == source_id,
                        FeedItem.external_id.in_(article_ids),
                    )
                ).all()
            )
            # Читающая транзакция завершается до загрузки полных текстов.
            self.db.commit()

            new_ids = []
            for article_id in article_ids:
                if article_id in existing or article_id in seen:
                    skipped += 1
                else:
                    seen.add(article_id)
                    new_ids.append(article_id)

            fetcher, returns_raw_html = self._resolve_full_article_fetcher()
            extract_images = getattr(
                self.client, "extract_image_urls", HabrClient.extract_image_urls
            )
            fetched_bodies = await asyncio.gather(
                *(fetcher(article_id) for article_id in new_ids),
                return_exceptions=True,
            )
            for article_id, fetched_body in zip(new_ids, fetched_bodies, strict=True):
                raw = data.get("articleRefs", {}).get(article_id)
                if not isinstance(raw, dict):
                    logger.warning("Habr article %s is missing from articleRefs", article_id)
                    continue
                try:
                    article = HabrArticlePayload.model_validate(raw)
                    if isinstance(fetched_body, Exception):
                        logger.warning(
                            "Habr full text failed for article %s",
                            article_id,
                            exc_info=fetched_body,
                        )
                    raw_html: str | None = None
                    if returns_raw_html:
                        if isinstance(fetched_body, str) and fetched_body:
                            raw_html = fetched_body
                            content = self.client.clean_html(raw_html)
                        else:
                            content = ""
                    else:
                        content = (
                            fetched_body if isinstance(fetched_body, str) and fetched_body else ""
                        )
                    if not content:
                        content = self.client.clean_html(
                            article.text_html or (article.lead_data or {}).get("textHtml", "")
                        )

                    image_urls = extract_images(raw, raw_html=raw_html)
                    url = f"https://habr.com/ru/articles/{article_id}/"
                    title = self.client.clean_html(article.title_html)
                    author = article.author.alias if article.author else "Unknown"
                    published = article.time_published.astimezone(UTC).replace(tzinfo=None)
                    self.db.add(
                        FeedItem(
                            source_id=source_id,
                            external_id=article_id,
                            title=title,
                            body_text=content,
                            original_url=url,
                            author=author,
                            published_at=published,
                            raw_payload={
                                "kind": "habr_article",
                                "title": title,
                                "body_text": content,
                                "original_url": url,
                                "author": author,
                                "published_at": published.isoformat(),
                                "hubs": [hub.title for hub in article.hubs],
                                "tags": [tag.title_html for tag in article.tags],
                                "image_urls": image_urls,
                            },
                        )
                    )
                    saved += 1
                except Exception:
                    logger.exception("Habr article %s could not be stored", article_id)
            # Каждая страница сохраняется сразу: следующая может упасть.
            self.db.commit()

        if fetched and not saved and not skipped:
            raise ValueError("No fetched Habr articles could be stored")

        return HabrSyncResponse(fetched=fetched, saved=saved, skipped=skipped)

    def get_posts(self, limit: int = 20, offset: int = 0) -> list[FeedItem]:
        statement = (
            select(FeedItem)
            .join(Source, FeedItem.source_id == Source.id)
            .where(Source.type == SourceType.HABR)
            .order_by(FeedItem.published_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.db.scalars(statement).all())
