import { Fragment, type ReactNode } from 'react';
import { cn } from '@/lib/utils';
import { getSafeExternalUrl } from '@/utils/formatDomain';

export interface SafeMarkdownTextProps {
  text: string;
  inline?: boolean;
  className?: string;
}

function findLinkUrlEnd(
  line: string,
  urlStart: number,
): { end: number; hasAnyCloseParen: boolean } {
  let j = urlStart;
  let nested = false;
  let hasAnyCloseParen = false;

  while (j < line.length) {
    const ch = line[j];
    if (ch === '(') {
      if (nested) {
        return { end: -1, hasAnyCloseParen };
      }
      nested = true;
    } else if (ch === ')') {
      hasAnyCloseParen = true;
      if (nested) {
        nested = false;
      } else {
        return { end: j, hasAnyCloseParen: true };
      }
    }
    j += 1;
  }

  return { end: -1, hasAnyCloseParen };
}

function renderInlineTokens(line: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let plainStart = 0;
  let plainExtra = '';
  let matchIndex = 0;

  let noMoreBold = false;
  let noMoreCode = false;
  let noMoreLink = false;
  let noMoreCloseParen = false;

  const flushPlain = (endIndex: number) => {
    const chunk = plainExtra + line.slice(plainStart, endIndex);
    if (chunk) {
      nodes.push(chunk);
    }
    plainExtra = '';
  };

  let i = 0;
  while (i < line.length) {
    const ch = line[i];

    if (ch === '*' && line[i + 1] === '*' && !noMoreBold) {
      const closeIdx = line.indexOf('**', i + 2);
      if (closeIdx === -1) {
        noMoreBold = true;
      } else if (closeIdx > i + 2) {
        flushPlain(i);
        const key = `${keyPrefix}-${matchIndex}`;
        matchIndex += 1;
        nodes.push(
          <strong key={key} className="font-semibold">
            {line.slice(i + 2, closeIdx)}
          </strong>,
        );
        i = closeIdx + 2;
        plainStart = i;
        continue;
      }
    } else if (ch === '`' && !noMoreCode) {
      const closeIdx = line.indexOf('`', i + 1);
      if (closeIdx === -1) {
        noMoreCode = true;
      } else if (closeIdx > i + 1) {
        flushPlain(i);
        const key = `${keyPrefix}-${matchIndex}`;
        matchIndex += 1;
        nodes.push(
          <code
            key={key}
            className="rounded bg-muted px-[5px] py-px font-mono text-[0.9em] text-foreground"
          >
            {line.slice(i + 1, closeIdx)}
          </code>,
        );
        i = closeIdx + 1;
        plainStart = i;
        continue;
      }
    } else if (ch === '[' && !noMoreLink) {
      const closeBracket = line.indexOf(']', i + 1);
      if (closeBracket === -1) {
        noMoreLink = true;
      } else if (
        closeBracket > i + 1 &&
        line[closeBracket + 1] === '(' &&
        !noMoreCloseParen
      ) {
        const urlStart = closeBracket + 2;
        const { end, hasAnyCloseParen } = findLinkUrlEnd(line, urlStart);
        if (!hasAnyCloseParen) {
          noMoreCloseParen = true;
        }
        if (end > urlStart) {
          const label = line.slice(i + 1, closeBracket);
          const rawUrl = line.slice(urlStart, end).trim();
          const safeUrl = getSafeExternalUrl(rawUrl);
          if (safeUrl) {
            flushPlain(i);
            const key = `${keyPrefix}-${matchIndex}`;
            matchIndex += 1;
            nodes.push(
              <a
                key={key}
                href={safeUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="text-primary underline underline-offset-2 hover:text-primary/80"
                onClick={(event) => event.stopPropagation()}
              >
                {label}
              </a>,
            );
          } else {
            plainExtra += line.slice(plainStart, i) + label;
          }
          i = end + 1;
          plainStart = i;
          continue;
        }
      }
    }

    i += 1;
  }

  flushPlain(line.length);
  return nodes;
}

const BULLET_LINE_PATTERN = /^\s*[-*•]\s+(.*)$/;

type ParagraphSegment =
  | { kind: 'list'; items: string[] }
  | { kind: 'text'; lines: string[] };

function splitParagraphIntoSegments(paragraph: string): ParagraphSegment[] {
  const segments: ParagraphSegment[] = [];
  for (const line of paragraph.split('\n')) {
    const bulletMatch = BULLET_LINE_PATTERN.exec(line);
    if (bulletMatch) {
      const last = segments[segments.length - 1];
      if (last && last.kind === 'list') {
        last.items.push(bulletMatch[1]);
      } else {
        segments.push({ kind: 'list', items: [bulletMatch[1]] });
      }
    } else {
      const last = segments[segments.length - 1];
      if (last && last.kind === 'text') {
        last.lines.push(line);
      } else {
        segments.push({ kind: 'text', lines: [line] });
      }
    }
  }
  return segments;
}

export function SafeMarkdownText({
  text,
  inline = false,
  className,
}: SafeMarkdownTextProps) {
  const normalized = (text ?? '').replace(/\r\n/g, '\n').trim();
  if (!normalized) {
    return null;
  }

  if (inline) {
    const singleLine = normalized.replace(/\n+/g, ' ');
    return <>{renderInlineTokens(singleLine, 'inline')}</>;
  }

  const paragraphs = normalized
    .split(/\n{2,}/)
    .map((paragraph) => paragraph.trim())
    .filter(Boolean);

  return (
    <div className={cn('flex flex-col gap-2.5', className)}>
      {paragraphs.map((paragraph, pIndex) => {
        const segments = splitParagraphIntoSegments(paragraph);
        return (
          <Fragment key={pIndex}>
            {segments.map((segment, sIndex) => {
              if (segment.kind === 'list') {
                return (
                  <ul
                    key={sIndex}
                    className="my-0 list-disc space-y-1.5 pl-4"
                  >
                    {segment.items.map((item, iIndex) => (
                      <li key={iIndex} className="break-words">
                        {renderInlineTokens(
                          item,
                          `p${pIndex}-s${sIndex}-i${iIndex}`,
                        )}
                      </li>
                    ))}
                  </ul>
                );
              }
              return (
                <p key={sIndex} className="m-0 break-words">
                  {segment.lines.map((line, lIndex) => (
                    <Fragment key={lIndex}>
                      {lIndex > 0 && <br />}
                      {renderInlineTokens(
                        line,
                        `p${pIndex}-s${sIndex}-l${lIndex}`,
                      )}
                    </Fragment>
                  ))}
                </p>
              );
            })}
          </Fragment>
        );
      })}
    </div>
  );
}
