const MONTHS_SHORT = [
  'янв',
  'фев',
  'мар',
  'апр',
  'мая',
  'июн',
  'июл',
  'авг',
  'сен',
  'окт',
  'ноя',
  'дек',
];

export function formatRelativeTime(
  isoDate: string | null | undefined,
  now: Date = new Date(),
): string {
  if (!isoDate) {
    return 'Недавно';
  }
  const date = new Date(isoDate);
  if (Number.isNaN(date.getTime())) {
    return 'Недавно';
  }

  const diffMs = now.getTime() - date.getTime();
  const diffMin = Math.floor(diffMs / 60_000);

  if (diffMin < 1) {
    return 'Только что';
  }
  if (diffMin < 60) {
    return `${diffMin} мин назад`;
  }

  const diffHours = Math.floor(diffMin / 60);
  if (diffHours < 24) {
    return `${diffHours} ч назад`;
  }

  const diffDays = Math.floor(diffHours / 24);
  if (diffDays === 1) {
    return 'Вчера';
  }
  if (diffDays < 7) {
    return `${diffDays} дн назад`;
  }

  const day = date.getDate();
  const month = MONTHS_SHORT[date.getMonth()];
  if (date.getFullYear() === now.getFullYear()) {
    return `${day} ${month}`;
  }
  return `${day} ${month} ${date.getFullYear()}`;
}

export function formatFullDate(isoDate: string | null | undefined): string {
  if (!isoDate) {
    return '';
  }
  const date = new Date(isoDate);
  if (Number.isNaN(date.getTime())) {
    return '';
  }
  const day = date.getDate();
  const month = MONTHS_SHORT[date.getMonth()];
  const hours = String(date.getHours()).padStart(2, '0');
  const minutes = String(date.getMinutes()).padStart(2, '0');
  return `${day} ${month}, ${hours}:${minutes}`;
}
