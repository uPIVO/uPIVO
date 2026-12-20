import { type ClassValue, clsx } from 'clsx';
import { extendTailwindMerge } from 'tailwind-merge';

const CUSTOM_TYPOGRAPHY_KEYS = [
  'h1',
  'h2',
  'h3',
  'body-large',
  'body',
  'body-medium',
  'body-semibold',
  'ui-medium',
  'ui',
  'caption-semibold',
  'caption-medium',
  'caption',
  'micro',
] as const;

const twMerge = extendTailwindMerge<'typography'>({
  extend: {
    theme: {
      radius: ['button', 'card', 'sheet'],
      shadow: ['card', 'shell', 'toast'],
    },
    classGroups: {
      typography: [{ text: [...CUSTOM_TYPOGRAPHY_KEYS] }],
    },
    conflictingClassGroups: {
      typography: ['font-size', 'leading', 'font-weight', 'tracking'],
      'font-size': ['typography'],
    },
  },
});

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
