import { Fragment, type ReactNode } from 'react';
import { getSafeExternalUrl } from '../../utils/formatDomain';
import styles from './SafeMarkdownText.module.scss';

export interface SafeMarkdownTextProps {
  text: string;
  inline?: boolean;
  className?: string;
}

const INLINE_TOKEN_REGEX =
  /(\*\*(?:(?!\*\*).)+?\*\*|`[^`\n]+?`|\[[^\]\n]+?\]\((?:[^()\n]+|\([^()\n]*\))+\))/g;

function renderInlineTokens(line: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let lastIndex = 0;
  let matchIndex = 0;

  INLINE_TOKEN_REGEX.lastIndex = 0;
  let match: RegExpExecArray | null = INLINE_TOKEN_REGEX.exec(line);

  while (match !== null) {
    if (match.index > lastIndex) {
      nodes.push(line.slice(lastIndex, match.index));
    }

    const token = match[0];
    const key = `${keyPrefix}-${matchIndex}`;
    matchIndex += 1;

    if (token.startsWith('**') && token.endsWith('**') && token.length > 4) {
      nodes.push(
        <strong key={key} className={styles.strong}>
          {token.slice(2, -2)}
        </strong>,
      );
    } else if (
      token.startsWith('`') &&
      token.endsWith('`') &&
      token.length > 2
    ) {
      nodes.push(
        <code key={key} className={styles.inlineCode}>
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith('[')) {
      const linkMatch = token.match(/^\[([^\]\n]+)\]\((.+)\)$/);
      if (linkMatch) {
        const [, label, rawUrl] = linkMatch;
        const safeUrl = getSafeExternalUrl(rawUrl.trim());
        if (safeUrl) {
          nodes.push(
            <a
              key={key}
              href={safeUrl}
              target="_blank"
              rel="noopener noreferrer"
              className={styles.link}
              onClick={(event) => event.stopPropagation()}
            >
              {label}
            </a>,
          );
        } else {
          nodes.push(label);
        }
      } else {
        nodes.push(token);
      }
    } else {
      nodes.push(token);
    }

    lastIndex = match.index + token.length;
    match = INLINE_TOKEN_REGEX.exec(line);
  }

  if (lastIndex < line.length) {
    nodes.push(line.slice(lastIndex));
  }

  return nodes;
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
    <div
      className={
        className ? `${styles.container} ${className}` : styles.container
      }
    >
      {paragraphs.map((paragraph, pIndex) => {
        const lines = paragraph.split('\n');
        return (
          <p key={pIndex} className={styles.paragraph}>
            {lines.map((line, lIndex) => (
              <Fragment key={lIndex}>
                {lIndex > 0 && <br />}
                {renderInlineTokens(line, `p${pIndex}-l${lIndex}`)}
              </Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}
