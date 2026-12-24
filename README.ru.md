[English](README.md) | Русский

# backlogist-toolkit

Набор небольших проверок качества для текстовых и веб-проектов: скрипты на Python без сторонних зависимостей находят битые кодировки, мёртвые ссылки, сломанную HTML-разметку и устаревшие документы, а git-хук pre-commit не даёт сделать коммит, если упала блокирующая проверка.

Устанавливать нечего. Скопируйте `quality-kit/` в свой проект и запустите скрипты.

## Гейты

Одиннадцать проверок могут упасть. У каждой есть файл-нарушитель в `examples/` и тест в `tests/`.

| Gate | Что ловит | Порог | Режим |
|---|---|---|---|
| `build-lint/mojibake` | Кракозябры от неверной кодовой страницы, включая дважды закодированную кириллицу, в html, js, css, md, yaml | >= 1 | fail |
| `build-lint/html_refs` | Локальные `src` и `href` в .html, ведущие на несуществующий файл | >= 1 | fail |
| `build-lint/encoding` | BOM, невалидный UTF-8, смесь CRLF и LF в одном файле | >= 1 | fail |
| `build-lint/tag_mismatch` | Незакрытые и лишние HTML-теги (script, style, svg и комментарии не учитываются) | >= 1 | fail |
| `build-lint/hardcoded` | `localhost`, `127.0.0.1`, `0.0.0.0` и значения `api_key`, `secret`, `password`, `token` в кавычках длиной от 8 символов в html, js, css; файлы со словами simulator, mock, test, spec, fixture в имени пропускаются | >= 1 | fail |
| `build-lint/duplicate_ids` | Один и тот же `id="..."` дважды в одном .html | >= 1 | fail |
| `doc-health/registry_sync` | Файлы .md и .yaml, которых нет в реестре документов, и строки реестра без файла | >= 1 | fail |
| `doc-health/links` | Битые относительные ссылки в .md (внешние ссылки, якоря и mailto пропускаются) | >= 1 | fail |
| `doc-health/headers` | Нет полей шапки (Purpose, Audience, Status, Created, Updated, Related) в первых 15 строках .md | >= 1 | fail |
| `doc-health/mojibake` | Кракозябры в .md, только семь одно-символьных шаблонов | >= 1 | fail |
| `doc-obligations` | У модуля нет документа (fail); код новее документа (warn) | >= 1 | fail, warn |

`fail` означает, что скрипт завершается с кодом 1. У `doc-obligations` `warn` тоже даёт код 1; различие только в статусе, который печатается по каждому модулю.

Ещё шесть проверок только сообщают и никогда не меняют код выхода: `build-lint/console`, `build-lint/todos`, `build-lint/file_size` (файлы длиннее 700 строк), `doc-health/language`, `doc-health/status_report` и `doc-health/stale`. Примеров для них нет.

## Запуск

Python 3.10 или новее, сторонних пакетов нет.

```
python3 quality-kit/build-lint.py --project .
python3 quality-kit/doc-health.py --project .
python3 quality-kit/quality-gate.py --project .
```

`quality-gate.py` запускает все три проверяющих скрипта и печатает только то, что упало. Коды выхода: 0 всё прошло, 2 есть находки, 3 проверка не запустилась. Установка хука pre-commit и каркаса документации описана в [quality-kit/DEPLOY.md](quality-kit/DEPLOY.md).

## Пример

У каждого файла-нарушителя в `examples/` есть лишний суффикс `.example`, чтобы проверки репозитория, в котором лежит этот набор, его не ловили. Скопируйте файл без суффикса и запустите его гейт:

```
mkdir try
cp examples/build-lint-duplicate_ids/bad/page.html.example try/page.html
python3 -I quality-kit/build-lint.py --check duplicate_ids --json --project try
```

Вывод, код выхода 1:

```json
{
  "checks": [
    {
      "check": "duplicate_ids",
      "issues": [
        {
          "file": "page.html",
          "duplicates": [
            {
              "id": "main",
              "lines": [
                5,
                6
              ]
            }
          ]
        }
      ],
      "files_with_issues": 1,
      "total_dupes": 1,
      "ok": false
    }
  ]
}
```

Команда для каждого из одиннадцати гейтов перечислена в [examples/README.md](examples/README.md). Те же файлы прогоняет `tests/test_gates.py` (`python3 -m pytest tests/`, нужен pytest).

## Инструменты

`tools/build-client-page.py` собирает из папки с markdown-файлами одну HTML-страницу с оглавлением. Только стандартная библиотека, запускается из пустой папки: `python3 tools/build-client-page.py --help`.

## Лицензия

MIT, см. [LICENSE](LICENSE). Copyright 2026 Katran Agency.

## Контакт

Issues отключены. Контакт: https://backlogist.com
