import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';

export function CardSkeleton() {
  return (
    <Card className="gap-3 rounded-card border-border-default bg-surface-card p-4 shadow-none">
      <div className="flex items-center justify-between gap-2">
        <Skeleton className="h-6 w-[116px] rounded-sm bg-surface-muted" />
        <Skeleton className="size-11 rounded-input bg-surface-muted" />
      </div>
      <Skeleton className="h-[18px] w-[92%] rounded-xs bg-surface-muted" />
      <Skeleton className="h-[18px] w-[68%] rounded-xs bg-surface-muted" />
      <Skeleton className="h-3.5 w-full rounded-xs bg-surface-muted" />
      <Skeleton className="h-3.5 w-[78%] rounded-xs bg-surface-muted" />
    </Card>
  );
}

export function FeedSkeleton({ count = 4 }: { count?: number }) {
  return (
    <div
      className="flex flex-col gap-3"
      aria-label="Загрузка ленты"
      role="status"
    >
      {Array.from({ length: count }).map((_, index) => (
        <CardSkeleton key={index} />
      ))}
    </div>
  );
}

export function RowSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div
      className="flex flex-col gap-2.5"
      aria-label="Загрузка списка"
      role="status"
    >
      {Array.from({ length: count }).map((_, index) => (
        <Card
          key={index}
          className="flex-row items-center gap-3 rounded-card border-border-default bg-surface-card p-4 shadow-none"
        >
          <Skeleton className="size-10 shrink-0 rounded-input bg-surface-muted" />
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            <Skeleton className="h-4 w-[65%] rounded-xs bg-surface-muted" />
            <Skeleton className="h-3 w-[42%] rounded-xs bg-surface-muted" />
          </div>
        </Card>
      ))}
    </div>
  );
}

export function DetailSkeleton() {
  return (
    <div
      className="flex flex-col gap-4 p-4"
      aria-label="Загрузка материала"
      role="status"
    >
      <Skeleton className="h-6 w-[124px] rounded-sm bg-surface-muted" />
      <Skeleton className="h-6 w-[92%] rounded-xs bg-surface-muted" />
      <Skeleton className="h-6 w-[68%] rounded-xs bg-surface-muted" />
      <Card className="gap-3 rounded-card border-border-default bg-surface-card p-4 shadow-none">
        <Skeleton className="h-3.5 w-full rounded-xs bg-surface-muted" />
        <Skeleton className="h-3.5 w-full rounded-xs bg-surface-muted" />
        <Skeleton className="h-3.5 w-[78%] rounded-xs bg-surface-muted" />
      </Card>
      <RowSkeleton count={2} />
    </div>
  );
}
