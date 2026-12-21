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

describe('cn typography merge', () => {
  it('preserves custom typography utilities together with color classes', () => {
    expect(cn('text-caption-medium', 'text-text-secondary')).toBe(
      'text-caption-medium text-text-secondary',
    );
    expect(cn('text-caption-semibold', 'text-action-primary')).toBe(
      'text-caption-semibold text-action-primary',
    );
    expect(cn('text-body-semibold', 'text-text-on-action')).toBe(
      'text-body-semibold text-text-on-action',
    );
  });

  it('resolves conflicting custom typography utilities to the last one', () => {
    expect(cn('text-caption-medium', 'text-caption-semibold')).toBe(
      'text-caption-semibold',
    );
    expect(cn('text-h1', 'text-body')).toBe('text-body');
  });

  it('replaces Button and Badge default font-size/weight with custom typography', () => {
    expect(
      cn('text-sm font-medium', 'text-body-semibold text-text-on-action'),
    ).toBe('text-body-semibold text-text-on-action');
    expect(
      cn('text-xs font-medium', 'text-caption-medium text-text-secondary'),
    ).toBe('text-caption-medium text-text-secondary');
  });

  it('preserves explicit overrides after custom typography and unrelated font utilities', () => {
    expect(cn('text-ui-medium', 'font-semibold', 'text-accent-favorite')).toBe(
      'text-ui-medium font-semibold text-accent-favorite',
    );
    expect(cn('font-bold', 'text-sm')).toBe('font-bold text-sm');
  });
});
