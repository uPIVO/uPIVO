import { useNavigate, useSearchParams } from 'react-router-dom';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import {
  SegmentedControl,
  type SegmentedOption,
} from '@/components/SegmentedControl/SegmentedControl';
import { TopBar } from '@/components/TopBar/TopBar';
import { Card } from '@/components/ui/card';

type DocumentTab = 'privacy' | 'terms';

const TAB_OPTIONS: ReadonlyArray<SegmentedOption<DocumentTab>> = [
  { value: 'privacy', label: 'Конфиденциальность' },
  { value: 'terms', label: 'Условия' },
];

export function DocumentsPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const activeTab: DocumentTab =
    searchParams.get('tab') === 'terms' ? 'terms' : 'privacy';

  const handleBack = () => {
    const historyState = window.history.state as { idx?: number } | null;
    if (historyState && typeof historyState.idx === 'number' && historyState.idx > 0) {
      navigate(-1);
      return;
    }
    navigate('/about');
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Правовые документы"
        onBack={handleBack}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <SegmentedControl
          options={TAB_OPTIONS}
          value={activeTab}
          ariaLabel="Раздел правовых документов"
          onChange={(nextTab) => {
            setSearchParams({ tab: nextTab }, { replace: true });
          }}
        />

        {activeTab === 'privacy' ? (
          <Card className="gap-3 rounded-card border-border-default bg-surface-card p-4 shadow-none">
            <div className="flex flex-col gap-1">
              <h2 className="m-0 text-h3 text-text-primary">
                Политика конфиденциальности
              </h2>
              <span className="text-caption text-text-muted">
                Редакция от 20 декабря 2026 года
              </span>
            </div>

            <div className="flex flex-col gap-2.5 text-body text-text-secondary">
              <p className="m-0">
                Upivo обрабатывает только те данные, которые нужны для работы
                сервиса: адрес электронной почты, список подключённых источников,
                ваши темы, закладки, реакции и настройки дайджеста.
              </p>
              <p className="m-0">
                Пароль хранится в виде криптографического хеша. Доступ к
                аккаунту защищён серверной сессией. Мы не передаём личные
                данные третьим лицам и не используем их для рекламы.
              </p>
              <p className="m-0">
                Вы можете в любой момент удалить свой аккаунт в разделе профиля
                вместе со всеми настройками, сохранёнными материалами и
                историей дайджестов.
              </p>
            </div>
          </Card>
        ) : (
          <Card className="gap-3 rounded-card border-border-default bg-surface-card p-4 shadow-none">
            <div className="flex flex-col gap-1">
              <h2 className="m-0 text-h3 text-text-primary">
                Условия использования сервиса
              </h2>
              <span className="text-caption text-text-muted">
                Редакция от 20 декабря 2026 года
              </span>
            </div>

            <div className="flex flex-col gap-2.5 text-body text-text-secondary">
              <p className="m-0">
                Upivo собирает и объединяет публичные материалы из выбранных
                вами каналов Telegram, Habr, Reddit и YouTube. Права на
                оригинальные публикации принадлежат их авторам и площадкам.
              </p>
              <p className="m-0">
                Краткие пересказы и дайджесты формируются автоматически для
                удобного ознакомления. Перед принятием важных решений всегда
                сверяйтесь с первоисточником по прямой ссылке.
              </p>
              <p className="m-0">
                По вопросам работы сервиса и обработки обращений пишите на
                электронную почту support@upivo.ru.
              </p>
            </div>
          </Card>
        )}
      </main>
    </MobileShell>
  );
}
