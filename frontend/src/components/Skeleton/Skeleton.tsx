import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';

export function FeedSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div
      className="flex flex-col gap-3"
      aria-label="Загрузка ленты"
      role="status"
    >
      {Array.from({ length: count }).map((_, index) => (
        <Card
          key={index}
          className="gap-3 rounded-card border-border bg-card p-4 shadow-none"
        >
          <Skeleton className="h-6 w-[110px] rounded-full" />
          <Skeleton className="h-[18px] w-[92%] rounded-md" />
          <Skeleton className="h-[18px] w-[68%] rounded-md" />
          <Skeleton className="h-3.5 w-full rounded-md" />
          <Skeleton className="h-3.5 w-[78%] rounded-md" />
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
      <Skeleton className="h-6 w-[110px] rounded-full" />
      <Skeleton className="h-[18px] w-[92%] rounded-md" />
      <Skeleton className="h-[18px] w-[68%] rounded-md" />
      <Card className="gap-3 rounded-card border-border bg-card p-4 shadow-none">
        <Skeleton className="h-3.5 w-full rounded-md" />
        <Skeleton className="h-3.5 w-full rounded-md" />
        <Skeleton className="h-3.5 w-[78%] rounded-md" />
      </Card>
    </div>
  );
}
