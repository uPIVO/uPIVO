# UI-контракты и взаимодействия: Исправления UX онбординга, ленты и пересчёта интересов

**Ветка**: `012-onboarding-feed-ux-fixes` | **Дата**: 2026-12-26 | **Спецификация**: [spec.md](../spec.md)

---

## 1. Навигация и черновик отложенной регистрации (US1)

| Экран / Действие | Условие | Ожидаемое поведение |
| --- | --- | --- |
| `RegisterPage` → клик по «Условия сервиса» / «Политика обработки персональных данных» → «Назад» | Пользователь ввёл поля и/или отметил чекбоксы | Все поля (`email`, `password`, `confirmPassword`) и чекбоксы (`acceptedTerms`, `acceptedPrivacy`) полностью сохранены из `onboardingDraftSlice`. |
| `RegisterPage` → «Продолжить» (новый пользователь) | Валидация и оба согласия пройдены | **API регистрации НЕ вызывается.** Данные фиксируются в `onboardingDraftSlice` (`isRegistrationFlow = true`), переход на `/onboarding/sources`. |
| `OnboardingSourcesPage` → «Назад» | `isRegistrationFlow === true` (`!session`) | Переход на `/register` с сохранёнными учётными данными и согласиями. Аккаунт не создан, редиректа в `/feed` нет. |
| `OnboardingSourcesPage` → добавление/удаление источника | `isRegistrationFlow === true` | Вызов `POST /api/sources/preview` (`skipAuth: true`), дедупликация по каноническому URL, сохранение в `onboardingDraftSlice` + `sessionStorage`. |
| `OnboardingInterestsPage` → «Перейти в ленту» или «Пропустить» | `isRegistrationFlow === true` | Вызов `POST /api/auth/register` с `{ email, password, sources, interests, complete_onboarding: true }`. При `201`: очистка черновика, установка сессии, переход в `/feed`. При `409`: показ понятной ошибки занятой почты + кнопка «Изменить почту» (`/register`) и «Войти» (`/login`), источники и интересы не теряются. |
| `OnboardingInterestsPage` → «Перейти в ленту» после `F5` | В памяти пустые `email`/`password`, но в `sessionStorage` есть `sources`/`interests` | Перенаправление на `/register` с пояснением «Введите почту и пароль заново после перезагрузки страницы»; источники и интересы сохранены. |
| `RegisterPage` → «Создать аккаунт» (`origin === 'live_guest'`) | Активная гостевая сессия (`session.isGuest === true`) | Без изменений: `POST /api/auth/guest/upgrade`, прямой переход в `/feed` с сохранением всех гостевых данных. |
| `RegisterPage` → «Создать аккаунт» (`origin === 'blocked_draft'`) | Пришли из заблокированного гостевого черновика | Атомарный `POST /api/auth/register` с гостевыми `sources` и `interests` + `complete_onboarding: true`, очистка `upivo_guest_v1`, переход в `/feed`. |

---

## 2. Трёхступенчатая иерархия кнопок и кликабельные `aria-disabled` кнопки (US4)

| Уровень | Назначение и примеры | Визуальные токены (Tailwind / CSS Custom Properties) | Интерактивность |
| --- | --- | --- | --- |
| **Tier 1 — Primary (активная)** | «Продолжить» / «Создать аккаунт» (`RegisterPage`), «Продолжить» (`OnboardingSourcesPage`, ≥ 1 источника) | `bg-action-primary text-text-on-action hover:bg-action-primary-pressed` (`#c84308`) | Штатное действие |
| **Tier 1 — Primary (`aria-disabled`)** | Те же кнопки, когда условия формы не выполнены | `bg-surface-muted text-text-muted border border-border-default cursor-not-allowed` (НЕ оранжевая) | Остаётся кликабельной (`aria-disabled="true"`, без нативного `disabled`); клик показывает конкретную ошибку валидации и переводит фокус на проблемное поле |
| **Tier 2 — Secondary Accent** | «Добавить источник» (`OnboardingSourcesPage`) | `bg-action-primary-soft text-action-primary border border-action-primary-border hover:bg-action-primary-soft-hover` | Чётко отличается от фона экрана, от Tier 1 и от Tier 3 |
| **Tier 3 — Neutral / Auxiliary** | «Открыть демо без настройки», «Пропустить», «Войти» | `bg-surface-subtle text-text-primary border border-border-default hover:bg-surface-muted` или `variant="ghost"` | Вспомогательные действия |

---

## 3. Строка «Обновить ленту» и подпись квоты/демо (US5)

- **Контейнер**: `flex flex-nowrap items-center justify-between gap-2 min-w-0` (одна горизонтальная строка на `320px`, `390px` и десктопе, без горизонтального скролла).
- **Кнопка слева**: `min-h-11 min-w-11 shrink-0 whitespace-nowrap` (тап-таргет ≥ 44×44 px).
- **Подпись справа**: `min-w-0 flex-1 text-right text-caption leading-tight text-text-muted`.
- **Точный текст для неограниченного демо-режима** (`block_reason === null && isGuestUnrestricted === true`):
  > `Ограничения на обновление выключены для демонстрации`

---

## 4. Мгновенная фильтрация ленты и стабильная фоновая догрузка (US2)

1. При выборе/снятии фильтра по платформе или источнику список карточек обновляется синхронно из `unfilteredPool` (< 100 мс), проверяя `card.source` и `card.related_sources`.
2. Если локальных совпадений > 0, они отображаются сразу; фоновый запрос дописывает отсутствующие карточки строго в конец списка (без перестановки верхних карточек и без дубликатов).
3. Если локальных совпадений = 0 и `isBackgroundSyncing === true`, показывается индикатор загрузки (`FeedSkeleton`), а не «Ничего не найдено». Пустое состояние показывается только после завершения фонового запроса с 0 карточек.
4. При быстром переключении фильтров устаревшие ответы (`requestId !== filterRequestId`) отбрасываются.
5. Изменение/сброс фильтров не вызывает `fetchFavorites`.

---

## 5. Пересчёт интересов на `/interests/edit` и `/feed` (US3)

- `EditInterestsPage` отправляет один `PUT /api/users/{user_id}/interests`.
- Тексты тостов после сохранения:
  - `queued` / `running`: `Интересы сохранены — подстраиваем ленту под новые темы…`
  - `rate_limited`: `Интересы сохранены. Пересчёт временно ограничен — попробуйте чуть позже.`
  - `idle` (пустой список или без изменений): `Интересы сохранены — лента обновлена`
- На `FeedPage` во время `recalculation.status === 'queued' | 'running'`:
  - Устаревший список карточек **не отображается** (чтобы исключить перемешивание на глазах); показывается `FeedSkeleton` и явный индикатор/баннер `Подстраиваем ленту под новые интересы…`.
  - Работает опрос `GET /api/users/{user_id}/interests/recalculation-status` каждые 2 с (с cleanup на unmount).
  - При получении `completed` / `completed_with_warnings` / `failed` опрос останавливается, автоматически вызывается `loadFeedPage({ reset: true })` и показывается честный итоговый тост (при `failed` — предупреждение без маскировки под успех).

---

## 6. Мгновенное восстановление прокрутки (US6)

- Перед переходом в `/item/:id` сохраняется `window.scrollY` в `feedSlice.scrollY`.
- При возврате на `/feed` восстановление выполняется в `useLayoutEffect` вызовом `window.scrollTo({ top: scrollY, left: 0, behavior: 'instant' })` при `scrollY > 0 && cardItems.length > 0`.
- Глобальный `html { scroll-behavior: smooth }` остаётся без изменений, но при возврате из карточки прокрутка происходит за 0 мс без видимого пролёта и мелькания верха страницы.
