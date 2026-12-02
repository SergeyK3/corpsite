# Кадровые процессы TEST: исходники и шаблоны

Эта ветка сохраняет реализацию заявлений на ежегодный и неоплачиваемый отпуск,
перевод, визирование и возврат на доработку, согласие замещающего, создание
проектов приказов и регистрацию. Исправление `89bb8ba5` распознаёт номера
книги `100 д` и `150ж` как серии `-д` и `-ж`.

## Источник и границы

Активный backend TEST на момент сверки — `20261202-direct-order-drawer-backend-v1`
(`source-sha.txt`: `f1c99de1`), frontend —
`20261202-direct-order-drawer-frontend-v1` (`source-sha.txt`: `6fc8e686`).
Сравнение файлов с нормализацией CRLF показало, что текущая ветка содержит весь
прикладной код этих сборок и более новые исправления редактора/списка проектов.
Миграция `testkkannex001` в Git зависит от `testmemowf001`, а в активном
backend — от `testleaveorder001`; переход от версии БД TEST к голове ветки
проверен на изолированной копии.

В активном backend остаются семь дополнительных файлов сборочного
сопровождения, не включённых в эту ветку: `reference-data/hire/accepted-position-links-20261126.json`,
`scripts/ops/test_employee_cleanup_alembic_bridge.py`,
`scripts/ops/test_employee_history_alembic_bridge.py`,
`scripts/ops/test_org_unit_cleanup_alembic_bridge.py`,
`scripts/ops/upgrade_cabinet_cleanup.py`, `scripts/release/apply_hire_catalog_20261126.py`,
`scripts/run_isolated_test_db.py`. Они не входят в маршруты заявлений и приказов.

## Снимки опубликованных шаблонов

Снимки получены из копии БД TEST; в них только идентификаторы шаблонов,
названия, тексты RU/KK и контрольные суммы. Заявления, сотрудники, авторы и
история согласования не экспортировались.

| Каталог | Вид | Версия в TEST | Восстановление |
| --- | --- | --- | --- |
| `personnel_application_templates` | `LEAVE.ANNUAL.GRANT`, `LEAVE.UNPAID.REQUEST`, `TRANSFER.REQUEST` | `v1` каждого вида | `python -m app.scripts.personnel_application_template_manifest plan/restore --type ... --version-number 1` |
| `personnel_order_templates` | `HIRE`, `LEAVE.ANNUAL.GRANT` | опубликованные `v2` | `python -m app.scripts.sync_personnel_order_templates --dry-run/--apply --type ...`, затем штатная публикация черновика |
| `personnel_order_template_variants` | `QUALIFICATION_CATEGORY`, отдельный вариант `template-1` | опубликованная `v2` | `python -m app.scripts.personnel_order_variant_manifest plan/restore --type QUALIFICATION_CATEGORY --source-template-id 1 --version-number 2` |

Для `restore` нужен `--actor-user-id` существующего пользователя целевой БД.
Скрипты отказываются перезаписывать другой опубликованный или черновой текст.
Изолированная репетиция восстановила неоплачиваемое заявление и отдельный
вариант квалификационного приказа через штатные действия создания черновика и
публикации; тексты RU/KK совпали с манифестами.

Данные сотрудников, заявления, приказы и подтверждение полноты книги остаются
только в БД TEST и не переносятся в Git. Новые виды шаблонов в этой ветке не
создаются; слияние в `master` и выкладка на PROD не выполнялись.
