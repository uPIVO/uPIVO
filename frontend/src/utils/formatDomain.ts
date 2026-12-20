export function getSafeExternalUrl(
  url: string | null | undefined,
): string | null {
  if (!url) {
    return null;
  }
  try {
    const parsed = new URL(url);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.toString();
    }
    return null;
  } catch {
    return null;
  }
}

export function formatDomain(url: string | null | undefined): string {
  if (!url) {
    return 'Первоисточник';
  }
  try {
    const parsed = new URL(url);
    const hostname = parsed.hostname.replace(/^www\./, '');
    const pathname = parsed.pathname.replace(/\/+$/, '');
    return `${hostname}${pathname}`;
  } catch {
    return url;
  }
}

export function pluralizeSources(count: number): string {
  if (count > 99) {
    return '99+ источников';
  }
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 === 1 && mod100 !== 11) {
    return `${count} источник`;
  }
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) {
    return `${count} источника`;
  }
  return `${count} источников`;
}

export function formatFoundPublications(count: number): string {
  const abs = Math.abs(count);
  const mod10 = abs % 10;
  const mod100 = abs % 100;
  if (mod10 === 1 && mod100 !== 11) {
    return `Найдена ${count} публикация`;
  }
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) {
    return `Найдено ${count} публикации`;
  }
  return `Найдено ${count} публикаций`;
}

export function isSafeImageUrl(url: string | null | undefined): boolean {
  if (!url) {
    return false;
  }
  if (url.startsWith('/') && !url.startsWith('//')) {
    return true;
  }
  return getSafeExternalUrl(url) !== null;
}

export function pluralizeCommentsBy(count: number): string {
  const abs = Math.abs(count);
  const mod10 = abs % 10;
  const mod100 = abs % 100;
  if (mod10 === 1 && mod100 !== 11) {
    return `по ${count} комментарию`;
  }
  return `по ${count} комментариям`;
}

export function pluralizePublicationsBy(count: number): string {
  const abs = Math.abs(count);
  const mod10 = abs % 10;
  const mod100 = abs % 100;
  if (mod10 === 1 && mod100 !== 11) {
    return `по ${count} публикации`;
  }
  return `по ${count} публикациям`;
}

export function pluralizeMaterials(count: number): string {
  const abs = Math.abs(count);
  const mod10 = abs % 10;
  const mod100 = abs % 100;
  if (mod10 === 1 && mod100 !== 11) {
    return `${count} материал`;
  }
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) {
    return `${count} материала`;
  }
  return `${count} материалов`;
}
