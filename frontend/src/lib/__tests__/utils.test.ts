import { describe, expect, it } from 'vitest';
import { cn } from '@/lib/utils';

describe('cn utility and @/* alias', () => {
  it('merges conditional and conflicting Tailwind classes', () => {
    const isHidden = false;
    expect(cn('px-2 py-1', isHidden && 'hidden', 'px-4')).toBe('py-1 px-4');
  });

  it('resolves custom project radius tokens against base shadcn rounded classes', () => {
    expect(cn('rounded-md', 'rounded-button')).toBe('rounded-button');
    expect(cn('rounded-xl', 'rounded-card')).toBe('rounded-card');
    expect(cn('rounded-lg', 'rounded-sheet')).toBe('rounded-sheet');
  });

  it('resolves custom project shadow tokens against base shadcn shadow classes', () => {
    expect(cn('shadow-sm', 'shadow-card')).toBe('shadow-card');
    expect(cn('shadow-sm', 'shadow-shell')).toBe('shadow-shell');
    expect(cn('shadow-md', 'shadow-toast')).toBe('shadow-toast');
  });
});
