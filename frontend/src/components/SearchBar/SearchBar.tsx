import { Search, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

export interface SearchBarProps {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  autoFocus?: boolean;
  onClear?: () => void;
  ariaLabel?: string;
  className?: string;
}

export function SearchBar({
  value,
  onChange,
  placeholder = 'Поиск по ленте',
  autoFocus = false,
  onClear,
  ariaLabel = 'Поиск',
  className,
}: SearchBarProps) {
  const handleClear = () => {
    onChange('');
    onClear?.();
  };

  return (
    <div
      className={cn(
        'relative flex h-12 w-full items-center rounded-input border border-border-default bg-surface-subtle transition-colors focus-within:border-border-focus focus-within:bg-surface-elevated',
        className,
      )}
    >
      <Search
        className="pointer-events-none ml-3 size-[18px] shrink-0 text-text-muted"
        strokeWidth={1.8}
        aria-hidden="true"
      />
      <input
        type="search"
        value={value}
        autoFocus={autoFocus}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        aria-label={ariaLabel}
        className="h-full min-w-0 flex-1 bg-transparent px-2.5 text-body text-text-primary outline-none placeholder:text-text-muted [&::-webkit-search-cancel-button]:hidden"
      />
      {value && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          onClick={handleClear}
          aria-label="Очистить поиск"
          className="size-11 shrink-0 rounded-input text-text-muted hover:bg-transparent hover:text-text-primary"
        >
          <X className="size-4" strokeWidth={2} />
        </Button>
      )}
    </div>
  );
}
