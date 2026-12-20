import type { FeedItemDetail } from '@/types/api';
import { getSafeExternalUrl, pluralizeSources } from './formatDomain';
import { formatFullDate } from './formatTime';

export function buildItemMarkdown(detail: FeedItemDetail): string {
  const title = detail.title?.trim() || 'Без названия';
  const lines: string[] = [`# ${title}`, ''];

  const metaParts: string[] = [];
  if (detail.is_cluster) {
    const sourcesCount = detail.related_items.length || detail.items_count;
    metaParts.push(`Объединено · ${pluralizeSources(sourcesCount)}`);
  } else if (detail.source?.name) {
    metaParts.push(detail.source.name);
  }
  if (detail.author?.trim()) {
    metaParts.push(detail.author.trim());
  }
  const formattedDate = formatFullDate(detail.published_at);
  if (formattedDate) {
    metaParts.push(formattedDate);
  }
  if (metaParts.length > 0) {
    lines.push(metaParts.join(' · '), '');
  }

  const safeUrl = getSafeExternalUrl(detail.original_url);
  if (safeUrl) {
    lines.push(`Оригинал: ${safeUrl}`, '');
  }

  const content = detail.deep_summary?.trim() || detail.summary?.trim();
  if (content) {
    lines.push(content, '');
  }

  if (detail.is_cluster && detail.related_items.length > 0) {
    lines.push('## Источники', '');
    for (const sourceItem of detail.related_items) {
      const itemTitle = sourceItem.title?.trim() || 'Без названия';
      const itemUrl = getSafeExternalUrl(sourceItem.original_url);
      if (itemUrl) {
        lines.push(`- [${itemTitle}](${itemUrl}) — ${sourceItem.source.name}`);
      } else {
        lines.push(`- ${itemTitle} — ${sourceItem.source.name}`);
      }
    }
    lines.push('');
  }

  return lines.join('\n').trim() + '\n';
}

export function buildItemMarkdownFilename(detail: FeedItemDetail): string {
  return `upivo-${detail.id}.md`;
}
