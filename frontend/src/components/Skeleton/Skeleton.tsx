import styles from './Skeleton.module.scss';

export function FeedSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div aria-label="Загрузка ленты" role="status">
      {Array.from({ length: count }).map((_, index) => (
        <div
          key={index}
          className={styles.card}
          style={{ marginBottom: 12 }}
        >
          <div className={`${styles.line} ${styles.badge}`} />
          <div className={`${styles.line} ${styles.title}`} />
          <div className={`${styles.line} ${styles.titleShort}`} />
          <div className={`${styles.line} ${styles.body}`} />
          <div className={`${styles.line} ${styles.bodyShort}`} />
        </div>
      ))}
    </div>
  );
}

export function DetailSkeleton() {
  return (
    <div
      className={styles.detailWrap}
      aria-label="Загрузка материала"
      role="status"
    >
      <div className={`${styles.line} ${styles.badge}`} />
      <div className={`${styles.line} ${styles.title}`} />
      <div className={`${styles.line} ${styles.titleShort}`} />
      <div className={styles.card}>
        <div className={`${styles.line} ${styles.body}`} />
        <div className={`${styles.line} ${styles.body}`} />
        <div className={`${styles.line} ${styles.bodyShort}`} />
      </div>
    </div>
  );
}
