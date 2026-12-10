# Работа студии концепт-арта и иллюстрации

Программа готовит рабочее пространство по утверждённому брифу и проверяет комплект заказа перед сдачей. Реализации на Python и Java используют общую схему PostgreSQL, принимают одинаковые команды и выводят результаты в TSV. При чтении вывода из канала используйте UTF-8. Для Java используйте параметр -Dfile.encoding=UTF-8, как в примерах ниже.

## Запуск

Выполняйте команды из корня проекта. Нужна доступная база PostgreSQL, в которой у вашей роли есть права на создание таблиц и запись. Для приведённого набора зависимостей используйте CPython 3.12 x64. Для Java нужны JDK 8 или новее и Maven. Для полного цикла проверок используйте JDK 17, Maven 3.9.11 и клиент PostgreSQL с psql в PATH. При первой сборке Maven скачивает зависимости, включая JUnit Jupiter 5.13.4 для тестов. Проверено на Python 3.12.14, JDK 17, Maven 3.9.11, pgJDBC 42.7.15 и PostgreSQL 18.6. При парольной аутентификации задайте PGPASSWORD в текущем сеансе. Схему достаточно инициализировать одной из двух команд init.

```powershell
$env:PGHOST = "127.0.0.1"
$env:PGPORT = "5432"
$env:PGUSER = "studio"
$env:PGDATABASE = "studio_practice"

python -m venv .venv
& .venv/Scripts/python.exe -m pip install -r python/requirements.txt
mvn -f java/pom.xml package

& .venv/Scripts/python.exe python/studio.py init
java '-Dfile.encoding=UTF-8' -jar java/target/art-studio-1.0.0.jar init
```

| Команда | Назначение |
| --- | --- |
| `init` | Создать таблицы и ограничения в базе |
| `prepare ROOT ORDER CLIENT TITLE BRIEF` | Прочитать бриф в UTF-8, завести заказ и создать папку для каждой позиции |
| `add-version ROOT ORDER ITEM REVISION FILE` | Зарегистрировать файл, уже помещённый в папку позиции. Передаётся только имя файла |
| `approve-version ORDER ITEM REVISION` | Зарегистрировать решение ответственного об утверждении версии |
| `check-delivery ROOT ORDER` | Проверить утверждения, файлы, расширения, декодирование изображений и контрольные суммы |

Бриф — файл UTF-8 с разделителем табуляции и колонками `code`, `title`, `format`. Поддерживаются PNG и JPEG. Коды заказа и позиций имеют длину от 1 до 32 символов. Допустимы заглавные латинские буквы, цифры, дефис и подчёркивание. Первый символ — буква или цифра. Номер версии — целое число от 1 до 2147483647 без знака и ведущих нулей. Для утверждения и готовности значимы зарегистрированные номер версии и SHA-256. Проверка возвращает код `0` и строки `READY` и `FILE` для готового заказа, код `2` и строки `BLOCKED` для позиций с замечаниями или код `1` при ошибке команды или данных.

В начале и конце полей брифа, имени заказчика и названия заказа программа убирает пробельные символы, включая неразрывный пробел. Поля из одних пробелов отклоняются. Имена файлов сохраняются без изменений. Например, `-draft.png` можно передать как последний аргумент add-version. В PowerShell передавайте это имя в кавычках, чтобы оболочка не отделила расширение. Перед аргументами команды допускается разделитель `--`. Для init аргументов нет, поэтому init -- возвращает код 1. Строки без разделителей, содержащие только пробелы, и пустые строки пропускаются. Строка с табуляциями считается записью. Если хотя бы одно поле пустое, программа отклоняет бриф и указывает номер строки.

При запуске Java 17 в Windows системная кодировка аргументов может исказить редкие символы. Если реквизиты скопированы из Word, перед запуском можно убрать лишние пробелы в PowerShell методами `$client.Trim()` и `$title.Trim()`. Это также удаляет узкий неразрывный пробел U+202F до передачи в JVM. В самом TSV допустимы оба вида неразрывного пробела.

Для каждой версии нужен отдельный файл. Имена в одной позиции сравниваются без учёта регистра. Повторный запуск init добавляет индекс для этой проверки и ограничения, запрещающие пустые реквизиты. Проверяются также коды заказов и позиций, имена без разделителей путей и управляющих символов. Если в старой базе есть пустые названия или имена заказчиков, заполните их по исходному брифу перед обновлением. При наличии старых совпадений сначала проверьте историю версий и устраните конфликты. Программа сама не меняет записи и не переименовывает файлы.

Если вместо папки позиции существует файл, подготовка прерывается. Ошибки в командах и входных данных выводятся в stderr. Обе программы проверяют CRC блоков PNG, завершение потока zlib и соответствие объёма распакованных данных размерам, глубине цвета и чересстрочному режиму из IHDR. После потока в последнем IDAT допускается заполнение. После IEND файл должен заканчиваться. Для JPEG программы проверяют структуру сегментов и требуют, чтобы первый маркер конца основного изображения совпадал с концом файла. Для чтения пикселей PNG в Python применяется Pillow, для JPEG — turbojpeg со строгим режимом обработки предупреждений. Java использует ImageIO и проверяет предупреждения декодера. Проверка рассчитана на статические PNG и JPEG. Восстановите утраченный оригинал либо зарегистрируйте и заново согласуйте изменённую работу. Готовый перечень выводится в консоль, файлы остаются на месте.

## Демонстрационный заказ

Код заказа создаётся с меткой времени. Python готовит папки и регистрирует версии. Java утверждает версии и проверяет комплект того же заказа. Команды из следующего раздела выполняйте в этом же сеансе PowerShell. Для вывода результатов SQL-запросов нужен клиент psql.

```powershell
$practicePython = ".venv/Scripts/python.exe"
$practiceOrder = "DEMO-" + (Get-Date -Format "yyyyMMddHHmmss")
& $practicePython python/studio.py prepare work $practiceOrder "Издательство" "Книжная серия" examples/brief.tsv
& $practicePython python/studio.py check-delivery work $practiceOrder

$practiceFiles = [ordered]@{
    "CONCEPT" = "concept-v1.png"
    "ILL-01" = "illustration.png"
    "ILL-02" = "illustration.jpg"
}
foreach ($practiceItem in $practiceFiles.Keys) {
    $practiceFile = $practiceFiles[$practiceItem]
    Copy-Item "examples/assets/$practiceFile" "work/$practiceOrder/$practiceItem/$practiceFile"
    & $practicePython python/studio.py add-version work $practiceOrder $practiceItem 1 $practiceFile
    java '-Dfile.encoding=UTF-8' -jar java/target/art-studio-1.0.0.jar approve-version $practiceOrder $practiceItem 1
}

java '-Dfile.encoding=UTF-8' -jar java/target/art-studio-1.0.0.jar check-delivery work $practiceOrder
psql -X -v "order_code=$practiceOrder" -v deliverable_code=CONCEPT -f database/queries.sql
```

## Проверка одной исправленной иллюстрации

После демонстрации можно повторить согласование одной позиции в том же сеансе PowerShell. Новое имя начинается с дефиса. До повторного утверждения в перечень входит первая версия, после него — вторая.

```powershell
Copy-Item examples/assets/concept-v2.png "work/$practiceOrder/CONCEPT/-draft.png"
& $practicePython python/studio.py add-version work $practiceOrder CONCEPT 2 '-draft.png'
java '-Dfile.encoding=UTF-8' -jar java/target/art-studio-1.0.0.jar check-delivery work $practiceOrder
java '-Dfile.encoding=UTF-8' -jar java/target/art-studio-1.0.0.jar approve-version $practiceOrder CONCEPT 2
& $practicePython python/studio.py check-delivery work $practiceOrder
```

## Проверка одной командой

Для испытаний нужна отдельная, заранее созданная база PostgreSQL. Укажите её в PGDATABASE, сохраните настройки сервера и пользователя из раздела запуска. При парольной аутентификации задайте PGPASSWORD для этого сеанса. Запустите из корня проекта.

```powershell
$env:PGDATABASE = "studio_practice_test"
& .venv/Scripts/python.exe tests/run_checks.py
```

Программа проверяет правила Python, выполняет сборку Maven с JUnit, применяет схему, запускает SQL-проверку с откатом и сравнивает обе программы. Для каждого запуска создаётся свой каталог check-runs с временем UTC и уникальным суффиксом. В summary.json записываются статус, код выхода, длительность каждого этапа по монотонным часам и имя журнала. При ошибке проверка останавливается, результаты завершённых этапов сохраняются. Каталог исключён из Git.

## Отдельные проверки

Для запуска 7 модульных тестов Python и 22 проверок JUnit не требуется подключение к PostgreSQL. Проверяются границы кодов и номеров версий, формат и кодировка брифа, сохранение порядка, недопустимые строки, файлы и очистка каталогов после сбоя.

```powershell
& .venv/Scripts/python.exe -m unittest discover -s tests -p test_rules.py -v
mvn -f java/pom.xml test
```

Файл database/check_constraints.sql после init проверяет внешний ключ, формат, уникальность версии и единственное утверждение, затем сверяет сохранность исходных строк. Транзакция завершается откатом. Запуск выполняется через psql с остановкой при первой непредусмотренной ошибке.

```powershell
psql -X -v ON_ERROR_STOP=1 -f database/check_constraints.sql
```

## Общие тесты

В tests/test_parity.py находятся 22 интеграционных сценария. T01–T19 и T21–T22 запускаются для обоих языков с сопоставлением кодов завершения и вывода. В T20 обе реализации по очереди регистрируют и утверждают рисунки одного заказа. Для запуска укажите отдельную тестовую БД в `PGDATABASE`. Тесты создают в ней заказы с уникальными кодами и оставляют эти записи для проверки запросами. Рабочие файлы сценариев создаются во временных каталогах. Для проверки двух имён одного файла нужна файловая система с поддержкой жёстких ссылок и право на их создание.

```powershell
$env:PGDATABASE = "studio_practice_test"
$env:STUDIO_JAVA_COMMAND = 'java -Dfile.encoding=UTF-8 -jar java/target/art-studio-1.0.0.jar'
& .venv/Scripts/python.exe -m unittest discover -s tests -p test_parity.py -v
```

Идентификаторы интеграционных сценариев соответствуют методам ParityTests.

| ID | Метод |
| --- | --- |
| T01 | `test_invalid_command_line` |
| T02 | `test_occupied_path_leaves_existing_data_intact` |
| T03 | `test_file_cannot_be_reused_for_another_revision` |
| T04 | `test_invalid_images_block_delivery` |
| T05 | `test_truncated_jpeg_scan_and_valid_replacement` |
| T06 | `test_unicode_whitespace_in_order_and_brief` |
| T07 | `test_leading_hyphen_in_artwork_name` |
| T08 | `test_preparation_is_repeatable_and_conflicting_brief_is_rejected` |
| T09 | `test_duplicate_brief_leaves_no_order` |
| T10 | `test_delivery_lists_all_issues_and_only_emits_manifest_when_ready` |
| T11 | `test_draft_does_not_replace_approval_and_edited_file_is_rejected` |
| T12 | `test_invalid_version_and_invalid_filename_are_rejected` |
| T13 | `test_png_stream_and_end_marker` |
| T14 | `test_utf8_manifest` |
| T15 | `test_database_constraints` |
| T16 | `test_blank_lines_and_empty_fields` |
| T17 | `test_empty_and_unknown_order` |
| T18 | `test_revision_conflict_keeps_original_approval` |
| T19 | `test_database_rejects_invalid_codes_and_paths` |
| T20 | `test_shared_order_between_implementations` |
| T21 | `test_png_pixel_count_and_final_padding` |
| T22 | `test_jpeg_end_marker_at_file_end` |

## Измерение покрытия

Измерение ниже относится к 22 интеграционным сценариям. Модульные проверки и самостоятельный SQL-скрипт в замер не входят. Для обычного запуска дополнительные инструменты не нужны. Для измерения покрытия используйте выделенную тестовую БД и собранный JAR из разделов выше. В примере для PowerShell все результаты нового запуска попадают в отдельный каталог. Запускайте из корня проекта. В пути к проекту допустимы пробелы.

```powershell
$practicePython = ".venv/Scripts/python.exe"
& $practicePython -m pip install coverage==7.10.7
$run = "coverage-runs/" + [guid]::NewGuid().ToString("N")
New-Item -ItemType Directory -Path $run | Out-Null
$repo = "https://repo.maven.apache.org/maven2/org/jacoco"
Invoke-WebRequest "$repo/org.jacoco.agent/0.8.13/org.jacoco.agent-0.8.13-runtime.jar" -OutFile "$run/agent.jar"
Invoke-WebRequest "$repo/org.jacoco.cli/0.8.13/org.jacoco.cli-0.8.13-nodeps.jar" -OutFile "$run/cli.jar"
$javaBefore = $env:STUDIO_JAVA_COMMAND
$coverageBefore = $env:COVERAGE_FILE
$modeBefore = $env:STUDIO_COVERAGE
try {
    $env:STUDIO_COVERAGE = "1"
    $env:COVERAGE_FILE = "$run/.coverage"
    $env:STUDIO_JAVA_COMMAND = "java -javaagent:$run/agent.jar=destfile=$run/studio.exec,append=true,includes=studio.* -Dfile.encoding=UTF-8 -jar java/target/art-studio-1.0.0.jar"
    & $practicePython -m unittest discover -s tests -p test_parity.py -v
    if ($LASTEXITCODE -ne 0) { throw "Ошибка испытаний" }
    & $practicePython -m coverage combine $run
    & $practicePython -m coverage report -m
    & $practicePython -m coverage json -o "$run/python.json"
    java -jar "$run/cli.jar" report "$run/studio.exec" --classfiles java/target/classes --sourcefiles java/src/main/java --xml "$run/java.xml" --html "$run/java"
} finally {
    $env:STUDIO_JAVA_COMMAND = $javaBefore
    $env:COVERAGE_FILE = $coverageBefore
    $env:STUDIO_COVERAGE = $modeBefore
}
```

Для Python в python.json в разделе totals сопоставьте covered_lines с num_statements и covered_branches с num_branches. В java.xml возьмите итоговые счётчики LINE и BRANCH на уровне report. Общее число равно сумме covered и missed. Учитываются только python/studio.py и классы приложения из пакета studio. Строки тестов и библиотеки в показатели не входят.
