import type { DigestDetailResponse } from '@/types/api';
import { getSafeExternalUrl, pluralizeSources } from './formatDomain';
import { formatFullDate } from './formatTime';

export function buildDigestMarkdown(digest: DigestDetailResponse): string {
  const title =
    digest.display_title?.trim() || digest.title?.trim() || 'Дайджест';
  const lines: string[] = [`# ${title}`, ''];

  const metaParts: string[] = [];
  if (digest.type === 'topic' && digest.topic?.trim()) {
    metaParts.push(`По теме: ${digest.topic.trim()}`);
  } else {
    metaParts.push('Общий дайджест');
  }
  const formattedDate = formatFullDate(digest.created_at);
  if (formattedDate) {
    metaParts.push(formattedDate);
  }
  metaParts.push(`${Math.max(1, digest.reading_time_minutes)} мин чтения`);
  if (digest.items.length > 0) {
    const uniqueSourceIds = new Set(digest.items.map((item) => item.source.id));
    metaParts.push(pluralizeSources(uniqueSourceIds.size));
  }
  lines.push(metaParts.join(' · '), '');

  if (digest.summary_text.trim()) {
    lines.push(digest.summary_text.trim(), '');
  }

  if (digest.main_story) {
    lines.push(`## ${digest.main_story.title}`, '');
    if (digest.main_story.body.trim()) {
      lines.push(digest.main_story.body.trim(), '');
    }
    if (digest.main_story.sources.length > 0) {
      for (const src of digest.main_story.sources) {
        const safeUrl = getSafeExternalUrl(src.url);
        lines.push(safeUrl ? `- [${src.name}](${safeUrl})` : `- ${src.name}`);
      }
      lines.push('');
    }
  }

  for (const story of digest.other_stories) {
    lines.push(`## ${story.title}`, '');
    if (story.body.trim()) {
      lines.push(story.body.trim(), '');
    }
    if (story.sources.length > 0) {
      for (const src of story.sources) {
        const safeUrl = getSafeExternalUrl(src.url);
        lines.push(safeUrl ? `- [${src.name}](${safeUrl})` : `- ${src.name}`);
      }
      lines.push('');
    }
  }

  if (digest.items.length > 0) {
    lines.push('## Источники', '');
    for (const item of digest.items) {
      const itemTitle = item.title?.trim() || 'Без названия';
      const safeUrl = getSafeExternalUrl(item.original_url);
      if (safeUrl) {
        lines.push(`- [${itemTitle}](${safeUrl}) — ${item.source.name}`);
      } else {
        lines.push(`- ${itemTitle} — ${item.source.name}`);
      }
    }
    lines.push('');
  }

  return lines.join('\n').trim() + '\n';
}

export function buildDigestMarkdownFilename(
  digest: DigestDetailResponse,
): string {
  return `upivo-digest-${digest.id}.md`;
}

export function getDigestRetentionLabel(
  createdAtIso: string,
  isFavorite: boolean,
  now: Date = new Date(),
): string {
  if (isFavorite) {
    return 'В избранном';
  }
  const createdMs = new Date(createdAtIso).getTime();
  if (Number.isNaN(createdMs)) {
    return 'Хранится 3 дн.';
  }
  const expiresMs = createdMs + 3 * 24 * 60 * 60 * 1000;
  const remainingHours = (expiresMs - now.getTime()) / 3_600_000;
  if (remainingHours <= 0) {
    return 'Удалится сегодня';
  }
  const days = Math.max(1, Math.ceil(remainingHours / 24));
  return `Удалится через ${days} дн.`;
}
