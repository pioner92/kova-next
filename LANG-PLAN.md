# План: язык на базе Kova с контрактами и (при необходимости) мостом к C++

Дата: 2026-12-28. Статус: **этапы 0–4 + фазы A, B, C, D + спринт инкрементальности + харденинг R1/R2 + харденинг R3/R4 (все 52 новых замечания: 11 P0, 21 P1, 20 P2 + 7 partial + 4 замечания B6 WIP закрыты с регрессионными тестами) + этап 4A (`B6` 9/9 budgets PASS) + этап 4B (`A1` изолированный гибридный пилот AQ) завершены**. Корпус `kprove`: **136/136** (с обязательным манифестом `corpus/manifest.tsv`, `0` ложных доказательств, `--no-cache`) + **16/16** R1/R2 + **19/19** R3/R4 soundness-групп на Z3 5.5.0 + cvc5 1.5.0; схемы подняты до `kprove-smt-v4` / `kprove-fn-v3` / `kprove-cert-v4` / `quint-cache-v3`; `aq_pilot/core` 45/45 `PROVED` (**654 VC** на **Z3 + cvc5**, `certified=31`); `rust_bridge` ABI v2 (`13/13` Z3+cvc5, `verified=13 rejected_or_stale=0` на `kprove-cert-v4` с точным membership-контролем); `libs/sqlite` 11/11 `--sanitize`/`--release` (16 SMT PROVED); `kbind` 24/24 регрессионных наборов + `run_example.sh` 19/19 PROVED; `quint-cached.sh --manifest` v3 зелёный; `worktree_scale.sh` 9/9 PASS (runtime geomean `0.965×` Rust `-O3`, активный пик диска `82.2 МиБ` на 10 worktree).
Главная целевая платформа: **Apple Silicon** (M3 Max: 10 P-ядер + 4 E-ядра, NEON 128 бит, без SVE/SME, линия кеша 128 байт).
Проект отдельный от AgentsQuarters: код живёт в `~/Documents/lang`.

## 1. Цель

Язык для работы многих агентов: быстрая сборка в параллельных worktree, малый расход диска, скорость уровня системного языка, простое подключение C (и при необходимости C++), проверяемая корректность.

**Решение:** не писать компилятор с нуля. Основа: Kova без форка. К ней добавляется:

- `kprove`: проверяет отсутствие паник без аннотаций (как SPARK/Ada) и контракты `//@` через SMT-решатель Z3 (линия Why3 / Dafny / Frama-C / Verus; от Rattle берём ревью по контрактам и честную модель угроз; от Blood — точные эффекты через статический анализ графа вызовов без форка);
- `kbind`: генератор C-обёрток (`*_bridge.cpp`, `c.h`) и безопасного Kova-модуля (`std::Cleanup`, `#c(...)`, `//@ effects c`, `T!CppError`) по C++-заголовкам через `clang++ -Xclang -ast-dump=json`; обычный C (например SQLite3) работает напрямую через встроенный `import c` + `c.h`.

Имена рабочие. Форк Kova делается только на этапе 4 и только при измеренной пользе.

**Чего принципиально НЕ добавляем:** макросы, зависимые типы (AnTT), сборщик мусора, `async/await`, второй бэкенд на LLVM, демон компилятора, покомпонентный кеш сборки компилятора (для доказательств Z3 кеш делаем — они намного дороже), сверку машинного кода до байтов (вместо этого — дифференциальное тестирование dev/`--sanitize` vs `--release`).

## 2. На чём основан план (подтверждено на этапе 0)

Проверено на реальном `kova 0.3.1` (`commit cf2205dfa6ee`), `Z3 5.5.0`, macOS 26.6.2 (`arm64`):

| Факт (измерено на этапе 0) | Что из него следует |
|---|---|
| `kova_compiler@0.3.1` подключается из внешнего репо через `kova add` (BLAKE3-хеш) + `libkova_cread.a` через `LIBRARY_PATH`/`CPATH` | `kprove` пишется на Kova через один модуль-адаптер `compiler.kova` |
| `lexer::tokenize` отдаёт `comments: List<Comment>` с точными байтовыми смещениями; `checked::Module` — полный типизированный HIR (`mir` — машинный IR) | `kprove` верифицирует `checked::Module` за ~7 мс; свой парсер Kova не нужен |
| Форматтер `kova check` полностью сохраняет `//@` во всех позициях | Контракты в `//@` безопасны без форка и видны в `kova doc` |
| Single-owner value-семантика и views без сохранённых ссылок | Нет произвольного mutable aliasing — SMT-кодирование существенно проще |
| Сборка 20 модулей: `58 мс` холодный release (`10.8×` быстрее Rust), `32.7 мс` уникальная правка + тест (`23×` быстрее Rust), 8 worktree = `0.38 MiB` (`30–256×` меньше диска) | Узким местом при работе 16 агентов станет **Z3**, а не компилятор — нужен общий кеш вердиктов и пул слотов Z3 |
| Runtime без проверок (`checks=false`): `1.01–1.06×` от Rust; с проверками (default): `1.20–1.56×` | Потолок ускорения этапа 4 (удаление доказанных проверок) — **16–34%** |
| Worktree одного репозитория делят кеш Kova (лимит `KOVA_CACHE_MIB`, по умолчанию 4 ГиБ) | Агенты всегда работают в `git worktree`, а не отдельных клонах |
| Проект принимает только issues, не PR | Версия Kova закреплена; форк — только при измеренной необходимости |

## 3. Что берём у каждого источника

| Источник | Берём | Не берём |
|---|---|---|
| Kova | Компилятор, линкер, кеш worktree, value-семантику без lifetimes, `import c`, симуляционные тесты `--seed` | |
| SPARK / Ada | Автоматическое доказательство отсутствия паник **без аннотаций**; контракт запрашивается, только если без него доказать нельзя | |
| Why3 / Dafny / Verus / Frama-C | Контракты `//@ requires`/`ensures`/`invariant`, VC-генерацию в Z3, vacuity check, инварианты типов, `docs/trust.md` | Интерактивные тактики на старте |
| Blood | Точные эффекты (`//@ effects fs.read, net`) по графу вызовов без форка; идею проверки моделей для протоколов | LLVM-бэкенд |
| Rattle | Принцип ревью по контрактам (отдельный diff контрактов), честный `docs/trust.md` | AnTT (зависимые типы), доказательство до байтов x86 |

## 4. Структура репозитория (`~/Documents/lang`)

```text
lang/
  bench/             бенчмарки Kova vs Rust, 20-модульный проект, results/STAGE0-REPORT.md, STAGE4-REPORT.md
  kprove/            верификатор (Kova + kova_compiler@0.3.1 + Z3 5.5.0 + cvc5 1.5.0, --package, --mutate, must_consume, modifies, cert-v2)
  kova_fork/         патч этапа 4 (`972` строки) и сборка `kova_proved` (M3 Max NEON + `kprove-cert-v2` с транзитивным `@dep` SHA-256)
  libs/sqlite/       нативная обёртка SQLite3 (`import c`, WAL, `foreign_keys`, RAII, линейный `//@ must_consume TxToken`)
  libs/yyjson/       нативная обёртка MIT `yyjson 0.13.0` (`import c`, RAII `JsonDoc`/`JsonWriter`, `0` утечек под `--sanitize`)
  aq_pilot/          пилот AgentsQuarters (`core/` 45/45 Z3+cvc5, SQLite WAL, `ClientRegistry`, loopback HTTP/1.1, PILOT-REPORT.md)
  rust_bridge/       автоматический мост Rust/Cargo (`build.rs` + Kova `export c fn` + `kprove-cert-v2` + `kova_proved`)
  kbind/             генератор моста C++ -> C ABI -> Kova (`clang++` AST JSON) + пример `kv_engine`
  corpus/            независимый корпус `124` файла (good/bad/unsupported/error + stage2)
  docs/contracts.md  язык контрактов, режимы CLI и архитектура kprove
  docs/trust.md      честная модель доверия (TCB)
```

## 5. Этапы

### Этап 0. Проверка основы (PoC) — ЗАВЕРШЁН

Подробные результаты: [bench/results/STAGE0-REPORT.md](bench/results/STAGE0-REPORT.md).
Все проверки 0.1–0.4, корректность, агентский DX, цикл сборки (`23×`) и диск на 8 worktree (`0.38 MiB`) пройдены. Runtime с `checks=true` — `1.20×` (`jsonl-table`) / `1.56×` (`tightloop`), но с `checks=false` — `1.01–1.02×` от Rust (подтверждает потолок этапа 4 в 16–34%). Принято решение идти дальше в этапы 1–2.

### Этап 1. `kprove`, минимальная версия + защита от ложных доказательств — ЗАВЕРШЁН

Поддерживаем: целые числа, `bool`, срезы только для чтения, `if`, `return`, локальные переменные (`let`/`var`, присваивания), `panic`, вызовы функций с контрактами. Всё остальное даёт `unsupported`.

**Результат этапа 1:** 66/66 корпус (независимый поток E), **0 ложных доказательств**, vacuity check, `--json` и `kprove diff` подтверждены.

### Этап 2. `kprove` для реального кода и роя агентов — ЗАВЕРШЁН (ядро)

Реализовано и проверено на корпусе из **100 файлов** (66 Stage 1 + 34 Stage 2, **0 ложных доказательств**) и реальном ядре парсинга `jsonl`:

- **Общий кеш доказательств и пул Z3 без демона (`kprove/src/cache.kova`):**
  - content-addressed кеш (`~/.cache/kprove/verdicts/`), SHA-256 по схеме + `z3 --version` + SMT + переменным модели; атомарная запись через `fs::Draft`; `unknown`/timeout не кешируются;
  - пул слотов Z3 через `fs::Lock` (`KPROVE_Z3_SLOTS`, по умолчанию 6) + `-memory:512`;
  - замер: 27 файлов `corpus/good` — `7041.5 мс -> 140.0 мс` (**`50.3×` ускорение**); стресс-тест 16 параллельных агентов с `KPROVE_Z3_SLOTS=4` — `2.37 с`, 0 гонок.
- **Циклы (`Stmt.Loop` и `Stmt.Range`, `break`, `continue`):**
  - индуктивные `//@ invariant` (проверка на входе, сохранение в конце и перед `continue`) и `//@ decreases` (`>= 0` и строгое убывание); автоматические границы/завершение для `for i in start..<end`.
- **Структуры и инварианты типов (`struct` + `//@ invariant`):**
  - скалярные `struct`, доступ `s.field`, присваивание поля, равенство `==`/`!=`, методы `fn (s: S).m()`;
  - `//@ invariant` на `struct` (например, `Percent` `value <= 100`) проверяется на каждом конструкторе/мутации и автоматически предполагается на параметрах/возвратах (включён в vacuity check).
- **Побитовые операции (`&`, `|`, `^`, `~`):**
  - точный мост Z3 `int2bv`/`bv2int` с сохранением диапазонов типов (подтверждает `fnv1a_bytes` и побитовые маски).
- **Статические контракты без Z3 (`kprove/src/static_checks.kova`):**
  - `//@ max_size N` (проверка размера/выравнивания структур под линию кеша 64/128 Б);
  - `//@ no_alloc` (транзитивная проверка графа вызовов + интерполяции/clone/C);
  - `//@ no_panic` (обязательное полное SMT-доказательство отсутствия паник);
  - `//@ effects pure | fs.read | fs.write | stdio | net | process | clock | random | env | c` (транзитивная проверка по графу вызовов; C-вызовы по умолчанию требуют `c`).
- **Доказанная замена оптимизированным кодом (`//@ equivalent <ref_fn>`):**
  - для бесцикловых функций Z3 доказывает побитовую эквивалентность быстрого варианта и эталона (подтверждены branchless `max_fast`, `abs_fast`, strength reduction `mul9_fast`, древовидная сумма `sum4_tree`; баги отвергаются с контрпримером).
- **Проверка на реальном коде `bench/kova/src/jsonl.kova`:**
  - `kprove` **автоматически нашёл два реальных бага переполнения** в коде этапа 0 (`start + nlen` в `find_bytes` и `v * 10 + digit` в `parse_u64_at`) — зафиксированы в `corpus/stage2/bad/`;
  - исправленное чистое ядро `corpus/stage2/good/jsonl_core.kova` (`Stats`, `ParsedLine`, `FindHit`, `find_bytes`, `parse_u64_at`, `bytes_eq`, `fnv1a_bytes`, `parse_line_slices`, 66 VC, `//@ no_alloc` + `//@ no_panic` + `//@ effects pure`) **доказано полностью**: **`605.5 мс`** холодный прогон, **`14.4 мс`** с кешем (**`42.0×` быстрее**, сильно ниже порога `< 1 с`).
### Этап 2+. Расширение `kprove` под реальный доменный код AgentsQuarters (P0 + P1) — ЗАВЕРШЁН

Реализовано поверх ядра этапа 2, проверено на **110 файлах корпуса** (66 Stage 1 + 44 Stage 2, **0 ложных доказательств**) и реальной политике `may_report` (S-12) из `AgentsRoomCustom/crates/core/src/teams/report_gate.rs`:

- **P0 — `enum` и `match` (`kprove/src/vc_p0.kova`):** unit-варианты `Enum.Variant`, полная ветвящаяся семантика `match` по `enum`, целым диапазонам, `String` и `?T` (`null` / payload-ветка). Проверено на машине состояний `TaskState.step_state` (`corpus/stage2/good/p0_state_machine_and_result.kova`, `171.2 мс` холодно / `14.0 мс` кеш).
- **P0 — `?T` и `T!E` (`vc_p0.kova`, `vc_stage2.kova`, `vc.kova`):** одноуровневые `?T` (`Int`, `bool`, `String`, `Enum`, `struct`) и `T!E`, операторы `null`, `??`, `.error`, `fail`, `try` (проверка `ensures` на ветке раннего возврата ошибки), проверки `null-deref`/`err-deref`. Неиспользуемые слоты (`null`/ошибка) моделируются свежими неограниченными SMT-символами (не константой `0`), чтобы незащищённый `ensures` гарантированно опровергался (`p0_optional_jsonl_find_bytes.kova`: `248.6 мс` / `12.2 мс`; `p0_optional_unguarded_null_ensures.kova` и `p0_result_bad_error_branch.kova` отвергнуты).
- **P0 — `String` и `?String`:** равенство/неравенство, `.len()`, строковые литералы в коде и контрактах через встроенную теорию строк Z3.
- **P0 — Реальная функция `may_report` (S-12 из AgentsQuarters):**
  - `corpus/stage2/good/p0_may_report.kova` (`StepAttemptState.may_report`, `//@ no_alloc`, `//@ no_panic`, `//@ effects pure`, полный двусторонний контракт `<==>`) — **`PROVED` (6 VCs, `82.8 мс` холодно / `10.9 мс` кеш)**;
  - `corpus/stage2/bad/p0_may_report_missing_active_check.kova` (убранная проверка `caller == active`) — **`REFUTED`** с конкретным контрпримером Z3;
  - `kprove diff` ловит ослабление контракта `may_report` (`CONTRACT_REGRESSION`, exit `5`) с контрпримером.
- **P0 — Аудит вызывающего кода и границы Rust/C FFI (`kprove --audit-callers`, `kprove/src/audit.kova`):**
  - выявляет `ffi-boundary-requires` (`export c fn`), `pub-boundary-requires` (`pub fn` с `requires`/инвариантами структур) и `unverified-caller` (вызовы из недоказанного или `static-effects`-кода в функции с контрактами), вывод в текст и `--json` (`"boundary_audit"`).
- **P1 — `mut`-параметры и `old(...)`:**
  - `mut Struct`, `mut []T` (`xs[i] = v` через SMT `(store arr idx val)` с сохранением `xs.len()` в циклах), `mut` скаляры, модульные вызовы с проверкой отсутствия алиасинга и перепроверкой инвариантов структур; `old(...)` запрещён в `requires` (`p1_mut_old_and_forall.kova`: `520.2 мс` / `12.7 мс`; `p1_mut_bad_old.kova` отвергнут).
- **P1 — Ограниченные кванторы `forall` / `exists`:**
  - `forall k in lo..<hi: body` и `exists i in lo..hi: body` с корректной областью видимости аксиом диапазона элементов среза (`fill_zero`, `bytes_eq_spec`, `find_first_zero_spec` доказаны; `p1_forall_off_by_one.kova` отвергнут).
- **Дифференциальный генератор тестов (`--emit-tests=<out.test.kova>`, `kprove/run_diff_test.sh`):**
  - генерирует исполняемые property-тесты из `//@ requires`/`ensures`/`equivalent` и прогоняет их под `kova test --sanitize` и `kova test --release` (подтверждено на `p0_may_report.kova`, `equivalent_branchless.kova`, `p0_optional_jsonl_find_bytes.kova`).
- **Следующие кандидаты из дорожной карты:** автоматическая интеграция с Cargo (`P1`: `build.rs` + C-ABI обёртка для смешанного проекта Rust + Kova) и этап 4 (`P2`: форк Kova с удалением доказанных runtime-проверок на M3 Max).

**Условие перехода этапа 2:** выполнено (ядро разбора и индексации `jsonl_core.kova` и доменная политика `may_report` доказаны, повторный прогон `10.9–14.4 мс << 1 с`, 110/110 корпус, 0 ложных доказательств, дифференциальная проверка `--sanitize` vs `--release` пройдена).

### M3 Max (`std::simd` NEON) — проверено на этапе 0

Подробно в [bench/results/STAGE0-REPORT.md](bench/results/STAGE0-REPORT.md): на M3 Max `std::simd` с `checks=true` даёт `22.3 мс` (`2.30×` от Rust) на `dot` и `14.6 мс` (`1.87×`) на `sum`, а с `checks=false` — **`9.8 мс` (`1.01×` от Rust)** на `dot` и **`9.2 мс` (`1.18×`)** на `sum` (C `clang -O3 -mcpu=apple-m3` — `4.7 мс` благодаря 4× unroll + NEON). Это подтверждает, что главное узкое место в плотных циклах Kova — проверки границ/переполнения внутри циклов (`checks=true`) и отсутствие локального `peak`/unroll, что даёт чёткий критерий для этапа 4.

### После этапа 2 (по мере необходимости)

| Что | Откуда | Зачем |
|---|---|---|
| Перепроверка вызывающих функций при merge | Модульная верификация | Две ветки верны по отдельности, но после слияния нарушают `requires` |
| Второй решатель (`cvc5`) для критичного кода | Практика SMT | Снижение доверия одному Z3 (стандартный SMT-LIB2 уже готов) |
| Опциональный режим `kprove --mutate` (только для `ensures`) | Mutation testing | Проверка, что `ensures` реально силён, не нагружая обычный цикл |
| Проверка моделей (`Quint`) для протоколов | Quint / Blood | Гонки, сетевые протоколы и распределённые состояния поверх чистых функций |
| Ресурсы с обязательным завершением (`//@ must_consume`) | Линейные типы Blood | Нельзя забыть `commit` или `rollback` до drop |

### Этап 3. C-библиотеки (SQLite3) и `kbind` (мост к C++) — ЗАВЕРШЁН

- **Поддержка `c.h` и `#c(...)` в `kprove` (`kprove/src/compiler.kova`, `kprove/src/contract.kova`):**
  - `kprove` автоматически находит `c.h` в корне пакета и читает его через `kova_compiler::check_c_header(...)`;
  - контракты `//@` корректно привязываются к функциям с пометками `#c(never_blocks)` / `#c(thread_bound)` / `#c(blocks)`;
  - функции с `//@ effects pure` при попытке вызвать C-функцию (`c::sqlite3_*` и т.п.) немедленно отклоняются (`REFUTED [effects]`).
- **Нативный пакет SQLite3 (`libs/sqlite/`):**
  - прямой `import c` + `c.h` + `libs = ["sqlite3"]` (без Rust и без генераторов);
  - single-owner RAII-хэндлы `Db` и `Stmt` (`implements std::Cleanup` -> `sqlite3_close_v2` / `sqlite3_finalize`, без алиасинга сырых указателей), `PRAGMA foreign_keys = ON`, `WAL`, `busy_timeout`, `bind_*`/`col_*` (int64, f64, text, blob, null), `db->transaction(...)` с авто-rollback при ошибке;
  - чистые хелперы (`map_sqlite_error`, `is_valid_bind_index`, `is_valid_col_index`, `clamp_busy_timeout_ms`) доказаны Z3 (`//@ no_alloc`, `//@ no_panic`, `//@ effects pure`), все 27 C-методов проверены `kprove --audit-callers` (`//@ effects c`);
  - все тесты пройдены под `kova test --sanitize` (ASan/LSan/UBSan, 0 утечек) и `kova test --release`.
- **Генератор C++20 -> C ABI -> Kova (`kbind/kbind.py`, `kbind/run_example.sh`):**
  - без сторонних Python-пакетов: парсит C++-заголовки через `clang++ -x c++ -std=c++20 -Xclang -ast-dump=json`;
  - поддерживает пространства имён, `enum class`, классы (`std::Cleanup` вызывает C++ `delete`, `const`-методы становятся read-only в Kova, не-`const` требуют `mut`), `std::string`/`std::string_view`, `std::vector<uint8_t>`, примитивы, свободные функции и безопасный перехват C++-исключений в `T!CppError`;
  - **SHA-256 кеш генерации и пообъектной компиляции + режим предкомпилированных библиотек (`--prebuilt-lib`, `--link-lib`):** повторный `kbind --build` ускоряется с `4 490.5 мс` до **`60.9 мс` (`73.7×`)**; поддерживается подключение готового `.a`/`.dylib` + `.hpp` без исходников C++; при правке `.kova` чистый модуль в приложении с зависимостью `sqlite` пересобирается и тестируется за **`15.8 мс`** (C/C++ не тормозят чистую Kova);
  - проверено на реальном C++20 `KvEngine` (`std::unordered_map`, строки, байты, enum, исключения): `kova test --sanitize` (ASan/LSan/UBSan по обе стороны Kova + C++, 0 утечек), `kova test --release` и `kprove --audit-callers` (19/19 функций).

### Этап 4. Форк Kova (`kova_proved`) и ансамбль с железом Apple Silicon M3 Max — ЗАВЕРШЁН

Подробный отчёт, ассемблер ARM64 и все таблицы `hyperfine`: [bench/results/STAGE4-REPORT.md](bench/results/STAGE4-REPORT.md).

- **Сертификат доказательств (`kprove --emit-proof-cert=<file.kproof>`, `kprove/src/cert.kova`):**
  - выпускается строго для функций с полным SMT-доказательством отсутствия паник (`vc_kind == "ok"`) и безопасных по вызывающим (без `requires`, либо приватных со всеми доказанными вызывающими) с SHA-256 исходного файла;
  - `kprove` расширен проверкой под-срезов `xs[lo..<hi]` и границ `std::simd` (`u32x4.load`), доказывая 4-канальные NEON-циклы (50 VC для `dot_simd_m3`) и отвергая короткие загрузки.
- **По-функционное снятие проверок (`kova_fork/patches/stage4_proved_m3max.patch`, 908 строк, `kova_fork/build_fork.sh`):**
  - `KOVA_PROVED_CERT` включает снятие проверок (`plan.checked = false`) **только** для сертифицированных функций в `--release` после живой сверки SHA-256 файла на диске (недоказанные функции и зависимости сохраняют 100% проверок, правка 1 байта без `kprove` возвращает проверки автоматически; кеш `code_reuse` изолирован по хешу сертификата).
- **Оптимизации под железо Apple Silicon M3 Max в бэкенде ARM64 (`src/mir/`):**
  - слияние `v0 +%= a *% b` в единую инструкцию NEON `mla.4s` / `mla.8h` / `mla.16b` / `mls` / `fmla` / `fmls` с привязкой аккумулятора в регистровом аллокаторе;
  - разделение базового адреса `base + (i << shift)` и сворачивание смещений `ldr q, [x4, #0x10/#0x20/#0x30]` (цикл `dot_simd_m3` сжался с 34 до **17 инструкций на 16 элементов**, 0 ветвлений проверок).
- **Замеры M3 Max (`hyperfine`, честные 60 проходов, побайтовое совпадение с Rust и C):**
  - **NEON `dot` (1M `u32` × 60):** `22.7 ms -> 10.2 ms` (**`-55.1%` / `2.23×`**, быстрее Rust `-O3` `10.4 ms`, `1.07×` от Clang `-O3 -mcpu=apple-m3` `9.5 ms`);
  - **NEON `sum` (1M `u32` × 60):** `14.3 ms -> 7.3–8.0 ms` (**`-44%..-48%` / `1.8–1.9×`**, паритет с Rust `7.8 ms`);
  - **`tightloop` (1M `u64` heapsort + 16× окно):** `182.6 ms -> 150.7 ms` (**`-17.5%`**, `1.06×` от Rust `142.4 ms`);
  - **`jsonl-table` (500k строк, 45.73 MiB):** `76.5 ms -> 72.0 ms` (`-5.9%`, 6 внутренних функций без проверок, внешний цикл таблицы остаётся проверенным).

**Условие этапа 4:** выполнено с большим запасом (`≥ 10%` на двух реальных нагрузках → получено `-55.1%`, `-44%..-48%`, `-17.5%` при 100% математической безопасности и минимальном патче 908 строк).

### Фазы A, B, D и трёхуровневый контур проверок (0 мс оверхеда на обычную разработку) — ЗАВЕРШЕНЫ

Подробный отчёт и замеры: [aq_pilot/PILOT-REPORT.md](aq_pilot/PILOT-REPORT.md).

**Ключевой архитектурный принцип (защита скорости Kova при 3–6+ параллельных агентах):**
- **Уровень 0 (повседневный цикл правки/теста — `kova check` / `kova test`, ~15–35 мс):** **0 мс SMT-оверхеда** — только компилятор Kova, общий worktree-кеш и быстрые тесты.
- **Уровень 1 (быстрый инкрементальный гейт перед коммитом — `kprove --package --audit-callers`, ~76–125 мс с кешем):** один проход компилятора по `kova.toml`, общий кеш `kprove-smt-v2` между worktree, zero-Z3 статические проверки (`no_alloc`, `effects`, `max_size`, `must_consume`) и честная сводка `COVERAGE` (`smt_proved`, `static_only`, `unsupported`, `audit`, `certified`).
- **Уровень 2 (глубокий гейт перед слиянием / для критичного ядра, opt-in):** `--solver=both` (Z3 5.5.0 + cvc5 1.5.0 с жёсткой проверкой `SOLVER_DISAGREEMENT`), `--mutate [--fn=<name>]`, `--emit-proof-cert` (`kprove-cert-v2` с `@meta` и транзитивным `@dep` SHA-256) + `kova_proved`, и внешний **Quint** для конкурентных протоколов/гонок.

**Реализовано в фазах A, B, D:**
- **Фазы A, B, D + спринт инкрементальной верификации и масштабирования (1/3/6/12 worktree) — ЗАВЕРШЕНЫ.**
  - Подробные замеры: [aq_pilot/PILOT-REPORT.md](aq_pilot/PILOT-REPORT.md) и [bench/results/WORKTREE-SCALE-REPORT.md](bench/results/WORKTREE-SCALE-REPORT.md).
  - **Single-flight дедупликация (`kprove/src/cache.kova` + `smt.kova`):** 256 персистентных lock-полос `inflight/sf-00..ff.lock` (строгий порядок `inflight -> slots`, 0 unlink-гонок, без демона) + лимит `KPROVE_CACHE_MIB` (по умолчанию `256 МиБ`) + телеметрия `--stats` и `"stats"` в `--json`. На **12 одновременных холодных worktree** (`6 960` VC) число запусков Z3 осталось ровно **`558`** (`1.00×` от одного worktree, **`12.00×` дедупликация**, `6 011` single-flight ожиданий), общее время выросло лишь с `12.50 с` до **`15.46 с` (`1.24×`)**.
  - **Модульный кеш функций + `--affected` (`kprove/src/fn_cache.kova`):** `kprove-fn-v1` кеширует `PROVED (ok)` по контрактам вызываемых функций (без их тел), но транзитивно хеширует тела чистых предикатов из контрактов и `//@ equivalent`, а zero-Z3 проверки (`no_alloc`, `effects`, `must_consume`) всегда гоняются вживую. `--affected=<csv>` отбирает затронутые функции по обратному графу вызовов/типов/констант и запрещает `--emit-proof-cert` при пропусках. Правка 1 функции в `aq_pilot/core`: `kova test` **43–63 мс** (1–12 wt), `kprove` **208 мс** (1 wt) / **441 мс** (6 wt) / **797 мс** (12 wt), тёплый `kprove` **41–65 мс** (1–12 wt), сверка с `--no-cache` — `PASS`.
  - **Детерминированная симуляция `testing::World` (`aq_pilot/src/http.test.kova`, `http_api.test.kova`, `client_registry.test.kova`):** HTTP security-гейты (симулированный TCP `127.0.0.1:0`) и 500 секунд виртуального протокольного времени (`30s` heartbeat + `5 мин` grace + откат NTP) выполняются за **2,51 мс** реального времени и автоматически кешируются Kova (`5/13 cached` на worktree, 100% воспроизводимость под `--seed=42/1337/7/99999`), при сохранении реального TCP+WAL smoke-теста на `(io: std::Io)`.
  - **Кеширующий Tier-2 Quint (`scripts/quint-cached.sh`, `specs/aq_report_gate.qnt`):** модель конкурентной гонки S-12 (отчёт / supersession / wake queue) доказана Quint `0.35.0` (`--backend=rust`, 2 000 трасс за `81 мс`, 3/3 race-теста); `quint-cached.sh` даёт content-addressed SHA-256 кеш с рекурсивным хешированием импортов и single-flight lock (4 одновременных агента → 1 прогон + 3 cache hit).
  - **Диск (`bench/worktree_scale.sh`):** 6 worktree + общие кеши Kova (`1.7 MiB`) и `kprove` (`2.5 MiB`) = **`45.6 MiB`** (12 worktree = **`87.2 MiB`**, в **58–112× меньше** лимита `< 5 GiB`).
- **Фаза B (`libs/yyjson` + `aq_pilot` HTTP/1.1):** обёртка над MIT `yyjson 0.13.0` (`7/7` `--sanitize`, `31/31` `kprove --solver=both`), loopback HTTP/1.1 сервер (`GET /v1/health`, `POST /v1/authorize`, `POST /v1/report`, `POST /v1/message`, `10/10` функций `http_security.kova` доказаны Z3+cvc5), `ClientRegistry` для `LifecycleState`; релизный бинарник **`489 KB`**, пиковый RSS **`3.7–4.0 MiB`**, **`8 000–9 764 req/s`** по реальному loopback TCP + SQLite WAL.
- **Фаза D (эргономика и документация):** `//@ modifies p.f1, p.f2` (фреймы для `mut`-структур внутри и у вызывающих), чистые предикаты в контрактах (`result.is_busy()`), обновлены `docs/contracts.md`, `docs/trust.md`, `aq_pilot/PILOT-REPORT.md`.
- **Что осознанно НЕ делаем (чтобы не раздувать компилятор и не проседать по скорости):** свой model checker вместо Quint, алгебраические эффекты с runtime-хендлерами (оставляем zero-cost статические `//@ effects`), Kani-подобный BMC с float/unrolling, независимые proof-checkers / ARM64 translation validation и полную самоверификацию компилятора (P2-исследования, не для ежедневного флоу).
- **Фаза C (`rust_bridge/` — автоматическая интеграция с Cargo `build.rs` + `export c fn`) — ЗАВЕРШЕНА:**
  - `rust_bridge/kova_ffi/` (`aq_bridge`): пакет Kova поверх `aq_pilot/core` без `fn main`, экспортирующий 7 C-ABI функций (`aq_bridge_abi_version`, S-12 `may_report`, AG-233 `authorize_action`, S-40 `validate_command_prefix`, US-75 `budget_reached` / `shown_cents`, M3 Max NEON `dot_u32_simd`) и 6 `export c const`; Kova сама собирает `libaq_bridge.a` (`609 KB`), `libaq_bridge.dylib` (`148 KB`) и `aq_bridge.h` (`3.1 KB`) с zero-copy `(ptr, len)` для `String` и `[]T`.
  - **Формальная граница FFI (`10/10` Z3 + cvc5, `140` VC, `0` `ffi-boundary-requires`):** ни одна `export c fn` не имеет `//@ requires` — все функции доказаны для любых сырых входов со стороны C/Rust (включая невалидные `u8`-теги и пустые срезы); `kprove-cert-v2` (`2.6 KB`) запечатывает все 8 транзитивных файлов (`aq_bridge` + `aq_pilot/core`).
  - `rust_bridge/rust_crate/` (`aq_kova_bridge`, 0 внешних крейтов): `build.rs` подписывается на `.kova`/`kova.toml` через `cargo:rerun-if-changed`, сверяет `#define AQ_BRIDGE_ABI_VERSION UINT32_C(1)` в сгенерированном `aq_bridge.h`, парсит линковочные флаги (`-lm`), поддерживает opt-in `AQ_KOVA_VERIFY=1` (`kprove --package --audit-callers`, жёстко роняет сборку при любом `AUDIT [ffi-boundary-requires]`) и `AQ_KOVA_PROVED=1` (`kova_proved` с `kprove-cert-v2`: **`verified=10 rejected_or_stale=0`**).
  - **Инкрементальность (0 мс оверхеда на правки Rust):** правка `src/lib.rs` вообще не запускает `build.rs` (`0.35 с` чистый `rustc`); правка `bridge.kova` при `AQ_KOVA_PROVED=1` попадает в тёплый `kprove` fn-кеш и пересобирает + перелинковывает крейт за **`0.74 с`**.
  - **Производительность через границу Rust → Kova FFI (`cargo test --release`, `black_box`, M3 Max, `7/7` parity-тестов и `clippy -D warnings`):**
    - NEON `dot_u32_simd` (`1M × 50`): стоковая `kova` `17.13 мс` (`3.90×` Rust) → `kova_proved` **`3.72–3.97 мс`** vs Rust `-O3` **`3.66–3.88 мс`** (**`1.02×` Rust**, ускорение **`4.3–4.6×`**; цикл сжался с 91 до **20 ARM64-инструкций** с `4× mla.4s` и 0 проверок границ);
    - NEON `dot_u32_simd` (`64K × 2000`, L2-hot): стоковая `kova` `38.41 мс` (`3.99×` Rust) → `kova_proved` **`9.52–10.51 мс`** vs Rust `-O3` **`10.36–11.06 мс`** (**`0.92–0.95×` — на 5–8% быстрее Rust `-O3` прямо через FFI!**);
    - одиночный FFI-вызов политики (`1M` вызовов): `may_report` **`20.9 нс/вызов`**, `validate_command_prefix` **`24.4 нс/вызов`** (zero-copy `&str`, 0 аллокаций).

- **Харденинг по итогам независимых ревью R1 (30 задач) и R2 (20 задач) — Этапы 1–3 ЗАВЕРШЕНЫ (34/50 закрыто кодом и тестами; остальные осознанно оставлены в Rust или запланированы на этап 4):**
  - **Поток 1 — Soundness `kprove`, кеш, `diff` и корпус (`K1–K5`, `K7`, `B4`, `T1`, `R2-001..R2-007`):**
    - `R2-001` (`vc.kova`): `VcItem.fact_count` — каждый VC проверяется строго на префиксе фактов на момент возникновения; `R2-002`: полный `ite`-join `mut`-переменных в `&&`/`||`/`??` и rolling `cur_env` в `if`; `R2-003`: финальный `continue` в exclusive `lo..<hi` добавлен в post-loop выходы; `R2-004`: полноценный рекурсивный вычислитель `const` + явный `UNSUPPORTED` (`kind=255`) вместо усечения до первого токена; `R2-005`: definedness VC для индексов и деления внутри `requires` с учётом порядка short-circuit guards; `K1`: точные `== lanes` для `.load` и `<= lanes` для `.load_padded`; `K2`: байтово-инъективное `\u{xx}` кодирование UTF-8 строк (0..255) на Z3 и cvc5.
    - `K5` + `K7` (`audit.kova`, `fn_cache.kova`): исчерпывающий IR-обход без wildcard (включая `ListSlice`/`StrSlice`/`StrLen`/пути присваивания/непрямые вызовы) и токен-скан констант в телах функций для `--affected`; `K3` + `K4` (`cert.kova`, `main.kova`): двойная неподвижная точка сертификации (транзитивная верификация `extra_files`-callees + запрет сертификации private helpers с открытой `pub`/`export` границей); `R2-006` + `R2-007` (`diff.kova`): квалифицированные имена методов `Type.method` и проверка семантики констант до текстового fast-path.
    - `B4` (`cache.kova`): учёт физических 4 KiB блоков APFS + `KPROVE_CACHE_MAX_FILES` + O(N log N) heapsort eviction; `T1` (`run_corpus.sh`, `run_stage2_corpus.sh`): repo-relative пути и ненулевой выход на любом несовпадении; схемы подняты до `kprove-smt-v3`, `kprove-fn-v2`, `kprove-cert-v3`.
    - Верификация: `kprove/test_r1_r2_soundness.sh` (**16/16 PASS**), корпус **136/136** (`--no-cache`, `0` ложных доказательств).
  - **Поток 2 — Форк `kova_proved`, Cargo bridge, Quint и бенчмарк (`K6`, `K8`, `B3`, `F2`-guard, `B7`, `R2-018`, `R2-019`):**
    - `K6`: отключено неявное слияние float `fmla`/`fmls` (сохранены битово-точные целочисленные `mla`/`mls`), `kova_proved` принимает строго `kprove-cert-v3` (`kova_fork/test_k6_float_fma.sh` PASS);
    - `B3` + `F2`: `build.rs` отслеживает каталоги `src/` рекурсивно, `c.h` и бинарники `kova`/`kprove`, и отклоняет неподдерживаемый/cross `TARGET` (`rust_bridge/test_b3_watch.sh` PASS; `AQ_KOVA_PROVED=1` `verified=10 rejected_or_stale=0`);
    - `K8` + `R2-018`: Quint-токенайзер для многострочных/транзитивных `import`, схема `quint-cache-v2`, обязательный manifest `specs/quint-manifest.tsv` (`all_invariants` + 3 named tests) с запретом пустого default-запуска (`scripts/test_quint_cached.sh` PASS);
    - `B7` + `R2-019`: `bench/run.sh` и `bench/gen_multi.py` очищены от абсолютных путей, работают в изолированном `mktemp -d`, разделяют `no-op` (`100/100 cached`) и честный fresh incremental edit с проверкой реально выполненных тестов.
  - **Поток 3 — `libs/sqlite`, транзакции `aq_pilot` и `kbind` (`S1–S3`, `R2-013`, `F1`, `B1`, `B2`, `A2`, `R2-014`, `R2-015`, `R2-017`, `R2-020`):**
    - `S1–S3` (`libs/sqlite/`): состояние транзакции по `sqlite3_get_autocommit` с сохранением ошибок rollback, привязка `TxToken` к `(db_id, tx_gen)` (`SqlError.InvalidToken`), точное чтение `TEXT` с встроенным `NUL` по `sqlite3_column_bytes` (`7/7` `--sanitize`/`--release`);
    - `R2-013` (`aq_pilot/src/store*.kova`): все многошаговые транзакции переведены на линейный `TxToken` (`//@ must_consume`, 0 нарушений в `kprove`, `14/14` `--sanitize`/`--release`);
    - `kbind` (`kbind/kbind.py`, `kbind/test_regressions.py` **8/8 PASS**): `take_cpp_string` через `ptr + out_len` (`F1`), `mut` in/out для C++ `T&` и отказ для неподдерживаемых ссылок (`R2-014`), разделение реальных C++-имён и C-ABI перегрузок (`R2-015`), уникальные `.o` по хешу пути (`B1`), depfiles `clang++ -MMD -MF` (`B2`), manifest управляемых prebuilt-библиотек `dylib <-> .a` (`R2-017`), детерминированные архивы `libtool -static -D` (`R2-020`) и отчёт `mapped/skipped` + `--strict` (`A2`).
  - **Харденинг по итогам независимых ревью R3 (26 находок) и R4 (26 находок) + 7 partial + 4 замечания B6 WIP — ЗАВЕРШЁН (все 52/52 + 7/7 + 4/4 закрыты с тестами):**
    - **Поток 1 — `kprove` (все 11 P0 + P1/P2 + `K7`/`B4`/`T1`/`R2-005`, схемы `kprove-smt-v4` / `kprove-fn-v3` / `kprove-cert-v4`):**
      - 11 P0: `R3-001` (mut-эффекты условия цикла в induction havoc), `R3-002` (изоляция package-local `const` по файлу и модулю), `R3-003` (канонический `lexer::decode_string` в DSL контрактов с отказом на невалидных escapes), `R3-004` producer (`kprove-cert-v4` с `@meta dep_count` и отсортированным каноническим `@dep` для всех `.kova`, `kova.toml`, `c.h`), `R3-007` (двухфазное вычисление аргументов вызова с чтением актуального `mut` на входе), `R3-008` (перечитывание актуального агрегата struct/slice после RHS), `R3-009` (привязка `//@ assert` к точной lexical `brace_depth` и `BraceSpan` внутри `match`/`if`/`loop`), `R3-010` (сохранение кванторных биндеров внутри `old(...)`), `R4-001` (резолв imported contract helpers по модулю/владельцу с отказом на неоднозначности), `R4-002` (отказ на дубликатах singleton-аннотаций `equivalent`/`max_size`/`effects`/`no_alloc`/`no_panic`/`must_consume`), `R4-003` (запрет зарезервированного `result` как биндера квантора).
      - P1/P2/partial: `R4-004` (representability аргументов хелперов), `R4-005` (эмиссия всех safety VC инлайновых хелперов под активными guards), `R4-006` + `R2-005` partial (definedness для payload `?T`/`T!E` и индексов/деления в `ensures`), `R4-007` (package-wide `//@ equivalent`), `R3-005`/`R3-006`/`R4-015` (semantic `diff`: `value↔mut`, раздельные pre/post SSA для `mut`, потеря `no_alloc`/`effects`), `K7` (настоящий fixpoint >8 проходов в `--affected`), `R4-024` (строгий лимит слотов решателя без обхода по timeout → `UNKNOWN`), `B4` (реальный `du -sk` + bounded GC), `R4-018` (`mutate`: `no_coverage` на 0/0, `capped`/`partial`), `R4-020`/`R4-021` (синхронизация `summary.error` и валидный JSON на всех error-ветках `diff`/`mutate`), `R3-025`/`R4-016`/`R4-017` (`gen_tests`: строгий manifest без тихих пропусков, расширение узких типов до `i64`, `requires`-ориентированное семплирование `usize >= 12` и `NO_SAMPLES`), `T1` (`corpus/manifest.tsv` с точным счётом всех бакетов).
      - Верификация: `kprove/test_r3_r4_soundness.sh` **19/19 PASS** (свежие Z3 + cvc5 + runtime oracle), `kprove/test_r1_r2_soundness.sh` **16/16 PASS**, корпус **136/136 PASS (`--no-cache`, 0 ложных доказательств)**, `aq_pilot/core` **45/45 PROVED (654 VC Z3+cvc5)**.
    - **Поток 2 — `kova_fork`, `rust_bridge`, `quint-cached.sh`, `worktree_scale.sh`:**
      - `R3-004` consumer (`stage4_proved_m3max.patch`): `kova_proved` принимает строго `kprove-cert-v4`, проверяет точное равенство множества исходников/зависимостей (`checked::Module` + рекурсивный скан `pkg_root/src`, `kova.toml`, `c.h`), fail closed на любой добавленный/удалённый файл (`test_r3_r4_fork.sh` PASS, `test_k6_float_fma.sh` PASS, `rust_bridge` `verified=13 rejected_or_stale=0`);
      - `R4-025`/`R4-026` (`kova_fork/build_fork.sh` + `start.kova`): убраны backticks из ошибки, строгая сверка pinned версии/коммита исходников, `kova` и `kova-runtime` (`cf2205dfa6ee`);
      - `R3-015` (`rust_bridge/rust_crate/build.rs`): `cargo:rerun-if-env-changed=PATH` + отслеживание resolved пути/версии бинарников + `toolchain.stamp` (`test_b3_watch.sh` PASS);
      - `R3-011`/`R3-012`/`R3-023`/`R3-024`/`R4-019` (`scripts/quint-cached.sh`, `quint-cache-v3`): effective main module в ключе, точный резолвер `.qnt` vs extensionless, отказ на `ignored` named tests через `--out=<json>`, валидация `max-samples >= 1`, явный `effective_seed` в ключе и receipt (`test_quint_cached.sh` PASS, `--manifest --no-cache` PASS);
      - `R3-026` + замечания R3 по `B6` WIP (`bench/worktree_scale.sh`): убран repo-wide `git worktree prune` (удаление только по per-run manifest), проверка `executed >= 1` на core И pilot integration (`52` + `288` тестов @ 10 wt), замер пикового активного диска ДО очистки (`82.2 МиБ` @ 10 wt), строгий full-token parity oracle (`sorted_ok==1`, режимы, суммы), хард-фейл на отсутствующих runtime-тестах — перезапуск `--reps=5`: **9/9 бюджетов PASS** (runtime geomean **`0.965×`** Rust `-O3` на `kprove-cert-v4`).
    - **Поток 3 — `kbind/kbind.py` (`kbind/test_regressions.py` 24/24 PASS + `run_example.sh` 19/19 PROVED):**
      - Закрыты `R3-013`, `B2` (`-I` shadow), `R3-014` (отказ на неизвестном enum tag), `R3-019` (широкие enum `i8..i64`/`u8..u64`), `R4-008` (`bool`-enum через Clang semantic probe), `R4-011` (каноническая политика enum-алиасов), `R3-016` (`const noexcept`), `R4-009` (`const T&` vs `T&&` typed dispatch), `R3-018`+`A2` (fail-closed для borrowed/view аргументов конструкторов), `R3-020` (прямой `*ptr` для примитивных `T&` и запрет алиасинга буферных `T&`), `R3-021` (возврат `std::string_view`), `R3-022` (отказ на throwing деструкторах + `noexcept` guard), `R4-012` (namespace-квалификация классов), `R4-013` (гигиенический нейминг ABI-параметров `kbind_*`), `R4-022` (запрет коллизии prebuilt с generated archive), `R4-023` (`.kbind_owned_sources.json` очистка при смене `--name`).
    - **Поток 4 — `libs/sqlite/` (11/11 `--sanitize`/`--release`, 16 SMT PROVED / 270 VC, `aq_pilot` 14/14 `--sanitize`/`--release`):**
      - Закрыты `R3-017` (`Stmt.reset()` возвращает отложенную ошибку `sqlite3_reset` и всегда очищает bindings), `S2` (отказ на сырых `BEGIN`/`COMMIT`/`END`/`ROLLBACK`/`SAVEPOINT`/`RELEASE` в `exec`/`prepare` + синхронизация `tx_gen`), `R4-010` (refcounted `KsqlDiag` сохраняет первичную ошибку через `Stmt`-cleanup и `ROLLBACK`), `R4-014` (строгий single-statement `prepare` с проверкой `pzTail` и запретом встроенного `NUL`).
  - **Этап 4A (`B6` — строгий multi-worktree Performance Budgets CI Gate, [bench/worktree_scale.sh](bench/worktree_scale.sh), [WORKTREE-SCALE-REPORT.md](bench/results/WORKTREE-SCALE-REPORT.md)) — ЗАВЕРШЁН (9/9 бюджетов PASS, `exit 0`):**
    - Ускорение холодного `kprove` в **`18.6×`** (`12.50 с -> 670 мс` на `aq_pilot/core`, 45 функций / 580→654 VC): батчевый однопроцессный инкрементальный SMT `(push 1)/(pop 1)` (`precheck_vcs_batched` с сохранением префикса `R2-001`, поддержкой `z3`/`cvc5`/`both` и fallback на одиночный `check_vc` при любом non-`unsat`) + атомарная запись кеша через `FileWriter` + POSIX `rename` (без APFS `F_FULLFSYNC` на каждый файл) + кеш батч-вердиктов (`b_*.v1`).
    - Замеры после всех фиксов R3+R4 на `1 / 2 / 6 / 8 / 10` параллельных worktree (`--reps=5`, дивергентные правки по всем 5 модулям `aq_pilot/core`, manifest реально выполненных тестов на core и pilot, 100% оракул `cached == --no-cache`, негативный контроль опровержения, активный пиковый физический APFS `du -sk` до очистки, `exit != 0` при любом `OVER`):
      - Edit -> affected core tests P95 (1 wt): **`29.8 мс`** (`<= 100 мс`) — **PASS**
      - Warm proof P95 (1 wt): **`27.28 мс`** (`<= 150 мс`) — **PASS**
      - 10 параллельных дивергентных правок core P95/агент: **`56.34 мс`** (`<= 250 мс`) — **PASS**
      - Changed proof (`--affected`) @ 10 wt P95: **`86.25 мс`** (`<= 1 000 мс`) — **PASS** (холодный параллельный `kprove` @ 10 wt: **`0.88 с`**, `56` запусков Z3, `5 994` single-flight ожиданий)
      - Cold core release build P95 (`rust_bridge/kova_ffi`): **`129.28 мс`** (`<= 200 мс`) — **PASS**
      - Warm pilot release build P95 (`aq_pilot`): **`444.69 мс`** (`<= 1 000 мс`) — **PASS**
      - Full pilot integration @ 10 wt P95 (`aq_pilot` 288 выполненных тестов): **`3 280.05 мс`** (`<= 5 000 мс`) — **PASS**
      - Активный пиковый физический диск @ 10 wt (`du -sk` до очистки): **`82.2 МиБ`** (`<= 5 120 МиБ`, в **`62.3×`** ниже лимита) — **PASS**
      - Runtime geomean vs Rust `-O3` (`kova_proved cert-v4`): **`0.965×`** (`<= 1.10×`: `dot_simd` `0.939×`, `sum_simd` `0.972×`, `tightloop` `0.985×`, full-token parity PASS) — **PASS**.
  - **Этап 4B (`A1` — изолированный гибридный пилот AgentsQuarters + `rust_bridge` ABI v2, [bench/aq_hybrid_pilot.sh](bench/aq_hybrid_pilot.sh), [AQ-HYBRID-PILOT-REPORT.md](bench/results/AQ-HYBRID-PILOT-REPORT.md)) — ЗАВЕРШЁН (0 расхождений):**
    - `rust_bridge` поднят до `AQ_BRIDGE_ABI_VERSION = 2` (добавлены `aq_bridge_team_run_is_terminal` и `aq_bridge_step_attempt_has_ended`, `13/13` Z3+cvc5, `208` VC за `524 мс` холодно, `0` audit-замечаний, `verified=13 rejected_or_stale=0`).
    - Изолированное подключение `--features kova-bridge` в detached `git worktree` боевого `AgentsRoomCustom` (автоочистка `trap`, основной репозиторий не затронут):
      - **Feature OFF (rollback):** `cargo test -p aq-core --test all` прошёл за `27.53 с` без влияния на продовый путь;
      - **Feature ON (live dual-execution + oracle):** все продовые тесты `aq-core --test all` + **1 951/1 951** differential oracle-кейсов (`is_terminal`, `has_ended`, `may_report` 972, `authorize_action` 936, `RunLimits::validate` 21 Unicode/fences) — **`0` расхождений** как под стоковой Kova debug, так и под release `AQ_KOVA_PROVED=1 AQ_KOVA_SOLVER=both` (`verified=13 rejected_or_stale=0`);
      - **Честный A/B-итог (R1 раздел 7.5):** правка `report_gate.kova` внутри Kova (`kova test` `25.3 мс` + `kprove --affected` `34.4 мс`) = **`59.8 мс`** (**`371.8×` быстрее** инкрементального цикла Rust `aq-core` `22 232.6 мс` + Z3/cvc5-доказательство); правка Rust в гибриде не трогает `build.rs` (`22 383.8 мс`, `1.01×` от baseline); но перелинковка Cargo после правки Kova всё равно платит цену линковщика Rust (`13 078.4 мс`) и сохраняет базовый `target/debug` `aq-core` (`398.9 МиБ`; при прогоне обеих конфигураций feature OFF+ON в одном `target/debug` он вырос до `689.8 МиБ`). Выигрыш по скорости и диску раскрывается, когда агенты итерируются внутри Kova-пакетов, а интеграционный Cargo-линк гоняется перед слиянием.
    - Боевая SQLite (`A3`, `R2-008..R2-012`), HTTP/SSE/IPC (`A4`), `serde` (`A8`), structured errors (`A9`), `needs_input` UI (`R2-016`), desktop/cross (`F2`) и C++ CAS (`B5`) осознанно остаются в Rust.

### Этап 5. Эволюция архитектуры (линии Rattle + Blood + Apple Silicon M3 Max) — ЗАВЕРШЁН

Выполнено без форка базового компилятора (сохранены быстрый native backend, встроенный линкер и общий кеш worktree):

- **Этап 5A — Явный типизированный CFG Verification IR (`--dump-vir`), `//@ ghost` и `//@ lemma` / `//@ use` (линия Rattle) — ЗАВЕРШЁН:**
  - `kprove/src/vir.kova`: явный типизированный CFG (`VirFunction`, `VirBlock`, `VirInstr`, `VirTerm`, инспекция через `--dump-vir`), структурная валидация всех переходов и лексической привязки `//@ assert` / `//@ ghost` / `//@ use` до запуска SMT, вывод loop-модификаций (`mod_locals` + `mod_ghosts`) и проверка ацикличности DAG лемм (`lemma_has_cycle`).
  - `//@ ghost let g = expr` / `//@ ghost g = expr`: zero-runtime-cost состояние доказательства (стоковый `kova test` компилирует те же файлы без единой лишней инструкции), запрет затенения локальных переменных, `ite`-слияние веток `if`/`else`, индуктивный havoc в циклах под `//@ invariant` и доступность в `assert`/`ensures`/`use`.
  - `//@ lemma` + `//@ use lem(args...)`: чистые немутирующие переиспользуемые леммы с доказательством предусловий в точке `//@ use`, запретом циклов и `mut`-параметров, включением в K3-замыкание сертификатов `kprove-cert-v4` (ложная лемма блокирует сертификацию вызывающей функции!), модульным кешем `kprove-fn-v4` и обратными рёбрами в `--affected`.
  - Верификация (`kprove/test_stage5_vir_ghost.sh`): **15/15 PASS** на свежем `--solver=both --no-cache` (Z3 5.5.0 + cvc5 1.5.0), 0 регрессий на `test_r1_r2_soundness.sh` (**16/16**), `test_r3_r4_soundness.sh` (**19/19**), корпусе (**136/136**, 0 ложных доказательств) и `aq_pilot/core` (**45/45 PROVED**, 654 VC Z3+cvc5, `certified=31`).
- **Этап 5B — Нативный shrinking + детерминированный `--seed`/`--replay` и консервативный Test Impact Analysis (линия Blood) — ЗАВЕРШЁН:**
  - **Shrinking & replay (`kprove/src/gen_tests.kova`, `kprove/run_diff_test.sh`):** до 64 детерминированных раундов минимизации контрпримеров прямо в Kova (беззнаковые/знаковые целые, строки, `?T`, срезы) с точной печатью минимального входа и команды `--replay=<seed>`. Проверено в `test_stage5_vir_ghost.sh` (`S5-13..S5-15`): скрытый порог `x >= 37` минимизируется до точного `(x=37)` с байт-в-байт идентичным `--replay=12345`, срез — до `(xs.len=2)`, чистый проход `--sanitize` + `--release` с 0 предупреждений.
  - **Test Impact Analysis (`scripts/kova-tia.py`, `scripts/test_kova_tia.sh`):** быстрый статический парсер Kova (`~20.5 мс` на `aq_pilot`, поддержка интерполяции `${...}`, instance/static-методов, транзитивных `[deps]`-пакетов и worklist-fixpoint без лимита хопов), строгий консервативный fallback (0 ложных пропусков на `kova.toml`/`c.h`/FFI/function pointers/удалённых файлах), `--run`, `--changed-from-git`, `--json` и `--verify-oracle`. Верификация: **24/24 PASS**, **0 пропущенных падений** на 4 мутантных оракулах и 11-хоповой цепочке констант; правка `src/client_registry.kova` (`3/14` тестов, без C/SQLite-линка) ускоряет честный fresh `--no-cache` прогон в **`14.72×`** (`91.56 мс` против `1 347.35 мс`).
- **Этап 5C — Аппаратный профилировщик Apple Silicon M3 Max и аудит микроархитектуры ([tools/m3_prof/m3_prof.py](tools/m3_prof/m3_prof.py), [M3-MAX-PROFILE-REPORT.md](bench/results/M3-MAX-PROFILE-REPORT.md)) — ЗАВЕРШЁН (`test_m3_prof.sh` exit 0):**
  - **Топология M3 Max (`sysctl`):** 10 P-ядер + 4 E-ядра, `96 GiB` unified RAM, линия кеша ровно **`128 B`**, P-core L1I `192 KiB` / L1D `128 KiB` / L2 `16 MiB` на кластер; NEON/DotProd/BF16/I8MM/FP16/LSE2 активны, SME/SVE отсутствуют.
  - **Эксперимент 1 (дизассемблирование `otool -tV` + `/usr/bin/time -l`, медиана 7 прогонов, bit-exact parity):**
    - `dot_simd`: стоковая Kova `88` инстр. (`31` guard, `36.44 мс`) → `kova_proved cert-v4` **`17` инстр. (`68 B` = 1 L128-линия, `4× mla.4s`, `70.59%` NEON, `0` guards/spills, `3.32 IPC`, `21.00 мс`)** — быстрее Rust `-O3` (`22.51 мс`) и в `4.5%` от Clang `-O3 -mcpu=apple-m3` (`20.10 мс`);
    - `sum_simd`: `46 -> 12` инстр. (`48 B`, `0` guards, `3.59 IPC`, **`20.74 мс`** vs Rust `-O3` `22.48 мс`);
    - `tightloop` (1M u64 heapsort + sliding window): `kova_proved` снял все проверки границ (`sift_down` `36 -> 22`, `sliding_window` `70 -> 12`, `0` guards) и прошёл за **`209.78 мс`** (**`1.34×` быстрее Rust `-O3`** `281.58 мс`, где Rust сохранил 5+1 bounds checks).
  - **Эксперимент 2 (128-байтовая локальность, иерархия кешей, false sharing):** SoA против 128B AoS (`kova_proved cert-v4`) даёт **`8.38×`** скалярно и **`19.82×`** с 4-way развёрткой (`57.93 GiB/s` hot); pointer-chasing подтверждает точный порог L1D `128 KiB` (`1.59–1.95 нс` → `5.79 нс` L2 → `128.8–133.2 нс` SLC/RAM); при false sharing выравнивание `128 B` быстрее x86-шага `64 B` в **`1.68×–1.80×`** (и до **`30.44×`** быстрее `8 B`).
  - **Эксперимент 3 (эмпирический вердикт по гипотезе R4 §6 `select_memory.kova` — ИСПРАВЛЕНО):** изначально подтвердился суперлинейный рост на одном гигантском блоке `N = 2048` (`807.3 мс`, `5.17×` медленнее стока, `alpha = 2.88–3.67`); после перевода `val_only_feeds_vec_ptr` / `defer_vec_addr_arith` на `O(1)` `s.sole(v)` + ограниченное окно `64` инстр. с ранним выходом `seen == total` время компиляции на `N = 2048` упало в **`7.9×`** (`807.3 мс → 102.5 мс`, **`0.78×` быстрее стокового `kova`** `130.8 мс`; single-block ratio `1.02×`, дельта `+1.8 мс`), вердикт **`LINEAR_OR_NEGLIGIBLE`** (`test_k6_float_fma.sh` + `test_r3_r4_fork.sh` + полный `test_m3_prof.sh` PASS).
  - **Эксперимент 4 (footprint и статический zero-alloc аудит):** `aq_pilot` `577.4 KiB` бинарник / `4.09 MiB` peak RSS; **14/14** горячих функций `//@ no_alloc` подтверждены с **`0` вызовами аллокатора** по машинному коду `otool -tV`.
- **Единый CLI-гейт и документация входа:** добавлены [scripts/lang-gate.sh](scripts/lang-gate.sh) (`--fast` Tier 0 / `--pr` Tier 1 / `--deep` Tier 2 + `--dry-run` / `--json` / `--audit-fn`, [test_lang_gate.sh](scripts/test_lang_gate.sh) **5/5 PASS**) и корневой [README.md](README.md).
- **Харденинг по итогам независимых ревью R5 (13 новых + 6 остатков + 1 WIP) и R6 (4 новых + 2 остатка + 2 WIP) — ЗАВЕРШЁН (0 P0, все P1/P2/остатки закрыты, кроме осознанного backlog R6-003 upstream 256B path / A8 JSON-контракт / VIR-исполнитель Этапа 6):**
  - **Поток 1 (`kprove`, схема `kprove-fn-v5`, [test_r5_r6_soundness.sh](kprove/test_r5_r6_soundness.sh) 13/13 PASS + 15/15 Stage 5 + 16/16 R1/R2 + 19/19 R3/R4 + 136/136 корпус `--no-cache`):** `R6-002` (каноническое кросс-юнитное сравнение сигнатур в `diff`: `u32x4 != i32x4`, инвариантность к `type_raw` при добавлении `struct Padding`), остаток `B4` (независимое соблюдение `KPROVE_CACHE_MAX_FILES` без `FORCE_GC` — 192 ≤ 257 файлов на `aq_pilot/core`), `R5-001` + `R5-WIP` (`let __shrink_steps` при 0 shrinkable params), `R5-006` (многозначный счётчик тестов `11/11` в `run_diff_test.sh`), `R5-007` (каноническое экранирование строк в `--emit-tests`), остаток `R4-016` (полный интервальный контроль `i64` по дереву выражений — `u16`×5 помечается `untranslated`), `R5-008` (`old()` в 0-param функциях), остаток `R3-009` (inline `//@ assert` после `let` на той же строке), остаток `R4-021` (единый JSON-форматтер для всех CLI-ошибок `diff`/`mutate`), `R6-WIP-01` (`old(formal)` в `//@ use` + запрет `result` в `//@ lemma`) и `R6-WIP-02` (`--dump-vir` выводит `VALIDATION ERRORS` и выходит `4`).
  - **Поток 2 (`libs/sqlite` 15/15 `--sanitize`/`--release` + 22 SMT PROVED / 348 VC Z3+cvc5; `libs/yyjson` 9/9 `--sanitize`/`--release`; `aq_pilot` 14/14):** `R6-001` (атомарность `Db.transaction` при авто-rollback `ON CONFLICT ROLLBACK`/`INSERT OR ROLLBACK`, включая ранее подготовленные `Stmt`), `R5-002` (SQL-сканер поддерживает `CREATE [TEMP|TEMPORARY] TRIGGER ... BEGIN ... END;` и `CASE ... END`, проверено на реальной миграции `v105.rs`), `R5-009` (замена неверного `#c(never_blocks)` на `#c(thread_bound)` у `reset`/`finalize`), остаток `R4-010` (`Db.last_error_message` отдаёт актуальную ошибку валидации вместо устаревшего `SQLITE_ROW`), `R6-004` (`JsonWriter` ускорен с `O(N²)` до `O(N)` через `seen_keys` + `yyjson_mut_obj_add_*` с сохранением замены дубликатов: **8 000 уникальных ключей за `0.433 мс`** вместо `~110 мс`, `~250×` быстрее, рост `2.01×` при удвоении).
  - **Поток 3 (`kbind`, `test_regressions.py` 28/28 PASS + `run_example.sh` 19/19 PROVED):** `R5-003` (распознавание variadic C++-деклараций `isVariadic` + отказ `--strict`, сохранение fixed overload), `R5-010` (предварительное резервирование синтетических Kova/C-ABI имён `destroy`/`to_c_tag`/`from_c_tag`/`cleanup`), `R5-011` (проверка `explicitlyDeleted` и `std::is_abstract<T>` для абстрактных классов), остаток `A2` (обход `LinkageSpecDecl` / `extern "C"` без тихих пропусков).
  - **Поток 4 (`rust_bridge` 8/8 Cargo + `clippy -D warnings` + `test_b3_watch.sh` PASS; `bench/`):** `R5-004` + остаток `R3-015` (рекурсивный обход `[deps]` path-пакетов в `build.rs` + отслеживание предшествующих каталогов `PATH` и SHA-256 бинарников в `toolchain.stamp`), `R5-005` + остаток `R3-026` + `R5-013` (`aq_hybrid_pilot.sh` вызывает неизменённую production `may_report_production`, чистит только свой worktree без `git worktree prune`, добавлен `CARGO_INCREMENTAL=1` и раздельные compile/test/proof замеры), `R5-012` (`worktree_scale.sh` явно разделяет `proof+test only` и per-worker `local_release_outputs_kib`).
- **Этап 6 — Канонический исполняемый VIR (`vc.kova` / `vc_p0.kova` / `vc_stage2.kova` / `vc_ergonomics.kova` напрямую исполняют `VirFunction.blocks`, закрытие наблюдения R5/R6) — ЗАВЕРШЁН И ПОДТВЕРЖДЁН A/B-ЗАМЕРОМ:**
  - Из пайплайна верификации полностью удалены дублирующие `exec_stmts`, `exec_stmt`, `check_asserts_up_to`, `collect_loop_clauses` и повторные обходы `body.stmts` / `file_brace_span` / `collect_modified_locals`. Вся верификация работает через **единый канонический механизм исполнения VIR** (`exec_vir_block` / `exec_vir_switch` / `exec_vir_loop` / `exec_vir_range_loop`, с семантическими операндами `VirInstr`/`VirTerm`, включая `cond=(x < y)` vs `cond=(x > y)` в `--dump-vir`): проверяемая функция понижается в `VirFunction`, а инлайновые чистые предикаты контрактов и эталоны `//@ equivalent` при необходимости понижаются в VIR по требованию (без привязки аннотаций тела).
  - **Строгий чередующийся A/B-гейт (`A = 5076129` vs `B = 5076129 + Direct VIR`, `kova 0.3.1 cf2205dfa6ee`, `Z3 5.5.0`, `cvc5 1.5.0`, Apple M3 Max, все 200+ тестов зелёные):**
    - **0. Сборка и размер самого `kprove` (перепроверка RSS):** 15 чередующихся холодных `kova build --release` полностью опровергли ранний одиночный выброс `+17.3%` — по 15 парам медиана RSS компилятора `1 298 → 1 319 MiB` (`+1.6%`, среднее `+0.34%`, внутри шума `±90 MiB`), а в финальном 5-rep прогоне время сборки ускорилось `7 103.8 → 6 642.9 мс` (**`-6.5%`**); размер бинарника `24 814.8 → 24 830.5 KiB` (`+0.06%`), `__text` `+0.04%`, LOC `+0.3%`.
    - **1. Обычные сборки и тесты пользовательского проекта `aq_pilot` (0% оверхеда без верификации):** стоковый `kova` не строит VIR; 5 чередующихся прогонов в пределах шума: `cold_build_rel` `2 876.0 → 2 879.2 мс` (`+0.11%`), `warm_build_rel` `385.0 → 379.8 мс` (`-1.35%`), `cold_test` `1 609.4 → 1 530.5 мс` (`-4.90%`), `warm_test` `867.5 → 872.2 мс` (`+0.55%`), `warm_check` `11.6 → 11.0 мс` (`-5.16%`), `cold_check` `51.3 → 53.6 мс` (`+4.44%`, при `-1.8%` в двух предыдущих сериях).
    - **2. Инкрементальная верификация (`aq_pilot/core`):**
      - правка листовой функции (`send_guard.kova::shown_cents`, 14/136 пересчитанных VC, `89.7%` VC cache hit, `8 hits / 1 miss`, 1 запуск Z3): полный цикл `edit → build → test → prove` `468.6 → 451.4 мс` (**`-3.7%`**); чистый `kprove --affected` по 15 контрбалансированным AB/BA прогонам `31.34 → 31.07 мс` (**`-0.86%`**, среднее `-4.0%`, разброс `3.51 → 1.36 мс`), RSS `35.31 → 35.27 MiB`;
      - правка контракта зависимой функции (`lifecycle.kova::make_transition` + 5 вызывающих, 65/156 пересчитанных VC, `58.3%` hit, `9 hits / 6 miss`, 6 запусков Z3): `kprove --affected` `96.64 → 96.64 мс` (**`0.00%`**), полный цикл `523.2 → 509.9 мс` (**`-2.54%`**), RSS `38.81 → 38.75 MiB`;
      - холодные полные прогоны (`--no-cache`): `aq_pilot/core` Z3 `-9.3%` (`580.8 → 526.6 мс`, `-2.2%` инстр.), `corpus` S1 `-9.5%`, S2 `-10.4%`, `--dump-vir` `-13.6%`.
    - **3. 8 параллельных `git worktree` (cold / warm / дивергентные правки + диск + защита от устаревшего кеша):**
      - холодная волна 8 wt: wall `733.6 → 670.7 мс` (**`-8.6%`**), worker P95 `722.8 → 668.3 мс` (**`-7.5%`**), пик RSS `344.7 → 338.0 MiB` (`-1.9%`), дедупликация идентична (`56` Z3 / `4 662` inflight waits);
      - тёплая волна 8 wt: wall `36.2 → 35.0 мс` (**`-3.4%`**), worker P95 `28.2 → 28.1 мс`, `0` запусков Z3;
      - 8 дивергентных правок (`kova test + kprove --affected + kova build --release`): холодная волна `3 700 → 3 539 мс` (**`-4.4%`**), тёплые волны `606/612 → 638/594 мс` (P95 `3 391 → 3 249 мс`, `-4.2%`), пик RSS медиана `862.6 → 806.0 MiB` (**`-6.6%`**), `8` Z3 (ровно по 1 на воркера);
      - фактический физический диск (`du -sk`, 8 worktree + `8× release` `4 672 KiB` + общие кеши `kova` и `kprove`): **`79.18 → 79.17 MiB` (`-0.01%`)**; отказ на сломанном контракте (stale-check) — `PASS` (`rc=1 REFUTED`, 0 блокировок и 0 устаревших хитов).
    - **4. Реальные release-бинарники, сертификаты и runtime-бенчмарки:** `aq_pilot` (`577.4 KiB`, `__text 448.8 KiB`) и `kova_proved stage4_bench` (`181.9 KiB`, `__text 124.2 KiB`) **совпали на `0.00%`**; для `stage4_bench` `.kproof` (13 функций, `sha256:a33ebf7a0d0b4d08`), итоговый Mach-O (`sha256:0f2324e454b9a6e5`) и машинный код ARM64 `__text` (`sha256:e7bdd5b9fb297670`) **битово идентичны** (подтверждает отсутствие дрейфа артефактов, а не runtime-ускорение от Direct VIR — мелкие колебания времени запуска идентичных бинарников относятся к системному шуму). Воспроизводимые скрипты и сырые JSON-данные сохранены в [bench/stage6_vir_full_gate.py](bench/stage6_vir_full_gate.py), [bench/stage6_vir_ab.py](bench/stage6_vir_ab.py), [bench/results/stage6-vir-ab-full.json](bench/results/stage6-vir-ab-full.json) и [bench/results/stage6-vir-elseif-ab.json](bench/results/stage6-vir-elseif-ab.json).
  - **Закрытие независимого ревью Direct VIR (8/8 пунктов: `VIR6-001`..`VIR6-003`, `RES-001`/`002`, `DOC-001`..`003`, [kprove/test_vir6_review.sh](kprove/test_vir6_review.sh) 10/10 PASS):**
    - **`VIR6-001` (P1):** модульный кеш функций повышен `kprove-fn-v5 → kprove-fn-v6` с явным ключом семантики `KPROVE_PROVER_SEMANTICS = "direct-vir-v1"` в `fn_modular_key` (`kprove-smt-v4` сохраняет точный хеш SMT-скрипта + версий решателей, `.kproof` `kprove-cert-v4` остаётся совместимым с `kova_proved`). Кросс-версионный тест с реальным `5076129` подтвердил `0 hits / 2 misses` на первом прогоне новой версии и `2 hits / 0 misses` на втором.
    - **`VIR6-002` (P2):** удалены устаревшие проверки `ctx.consumed_*` в `vc.kova`; структурная привязка аннотаций проверяется исключительно `vir_fn.validation_errors` (единообразно для `--dump-vir` и `verify`), отдельно от динамической достижимости (`env.terminated`): `//@ assert true` в недостижимом `if_join` после двух `return` даёт `PROVED` (`rc=0`), в достижимом `if_join` проверяет 3 VC и опровергает `assert false` (`rc=1`), а непривязанный `//@ assert` после прямого `return` даёт `rc=4` (`vir-validation`) в обоих режимах.
    - **`VIR6-003` (P2):** `VirTerm.Branch` в `vc.kova` распрямляет цепочки `else if` с общим `outer_join` и пустыми промежуточными блоками, сохраняя побочные эффекты `mut`-условий и вызывая `merge_live_branches` ровно один раз. Контрбалансированный ABBA A/B-замер (`reps=10`, [bench/stage6_vir_ab.py](bench/stage6_vir_ab.py), [stage6-vir-elseif-ab.json](bench/results/stage6-vir-elseif-ab.json)) против `5076129`:
      - `1` ветка: `3 → 3` decls, `2 540 → 2 540 B` (`0.00%`), wall p50 `51.47 → 50.69 мс` (`-1.52%`);
      - `12` веток: `3 → 3` decls (было `25`!), `6 391 → 6 391 B` (`0.00%`), wall p50 `47.25 → 47.15 мс` (`-0.21%`);
      - `24` ветки: `3 → 3` decls, `17 431 → 17 431 B` (`0.00%`), wall p50 `50.46 → 47.89 мс` (`-5.09%`);
      - `64` ветки: `3 → 3` decls, `106 231 → 106 231 B` (`0.00%`), wall p50 `62.49 → 62.71 мс` (`+0.35%`, было `+14.3%`!), verify p50 `23.0 → 23.0 мс` (`0.00%`).
    - **`RES-001` & `RES-002`:** добавлен `LoadedUnit.source_text_for(fn_file)` для безусловных `for { ... break }` в многофайловых пакетах (проверено в обоих порядках файлов на Z3+cvc5); `--dump-vir` печатает точные операторы составного присваивания (`+=`, `-=`, `.#field`, `[idx]`) и диапазоны (`..<` vs `..=`).
    - **`DOC-001`..`DOC-003`:** уточнены формулировки в `docs/trust.md`, `docs/contracts.md`, `README.md`, `LANG-PLAN.md`, зафиксирована 15-парная серия RSS и сохранены воспроизводимые A/B-скрипты и JSON-результаты.
- **Плавная миграция чистых backlog-free модулей AgentsQuarters (`aq-core` ↔ `aq_kova_bridge` под `--features kova-bridge`, `#![forbid(unsafe_code)]`, изолированный worktree `feat/kova-bridge-pilot`) — Батчи Kova-1..4 и 3 автономных верифицированных пакета `libs/` ЗАВЕРШЕНЫ (40 продакшн-функций `aq-core` переведены с 0 расхождений):**
  - **Batch Kova-1 (ABI v3):** `ops/secret_shapes.rs` (LB-105) + `ops/secrets.rs::validate_secret_name` (CM-73) + `run_limits`/`may_report`/`authorize_action` (8 функций; релизный A/B на `looks_like_secret` быстрее Rust `-O3` на `4.2%`).
  - **Batch Kova-2 (ABI v4):** `tool_policy` (S-29 / AG-40 / BW-3, кванторное доказательство непереопределяемости `LockedDeny`) + fail-closed `tool_catalog` (+7 функций → 15).
  - **Batch Kova-3 (ABI v5, 0 пересечений со всеми 89 открытыми тикетами Backlog):**
    - `triggers/admission_gate.rs` (`admit_automatic_trigger_launch`) + `triggers/launch.rs` (`launch_reason`) → [trigger_gates.kova](aq_pilot/core/src/trigger_gates.kova);
    - `context_growth.rs` (`mark_falls`, US-101 с границей `u64.MAX / 2` без переполнения) → [context_growth.kova](aq_pilot/core/src/context_growth.kova);
    - `telemetry/quotas.rs` (backlog-free арифметика: `QuotaWindowKind::from_minutes`/`duration_ms`, `compute_backoff_ms`, `QuotaPoll::next_ms`; `tells_the_same_as`/`stops_work` не тронуты ради `#96 PQ-2`) → [quota_schedule.kova](aq_pilot/core/src/quota_schedule.kova);
    - `json_numbers.rs` (`canonicalize_decimal_lexeme`, zero-alloc стековый буфер `280 B`, 287 VC доказаны Z3+cvc5) → вынесена в [libs/json_guard/src/decimal_canon.kova](libs/json_guard/src/decimal_canon.kova).
    - Релизный A/B на `canonicalize_decimal_lexeme` (200 000 вызовов): **Kova `18.29 мс` vs Rust `-O3` `19.49 мс` (`0.94×`, на `6.2%` быстрее через C-ABI FFI)**.
  - **Доработка `kprove` по итогам реального кода (`StrBytes` + `static_checks`, схема `KPROVE_PROVER_SEMANTICS = "direct-vir-v2"`):**
    - В [kprove/src/vc.kova](kprove/src/vc.kova) добавлена точная SMT-трансляция `ExprKind.StrBytes` (`.bytes()` на строковых литералах `<= 256` байт через бескванторные равенства `(= (select arr i) bi)`, мгновенно решаемые на Z3 и cvc5, и символьные строки через свежий массив + `str.len`); в [kprove/src/vir.kova](kprove/src/vir.kova) добавлена печать `.bytes()` в `--dump-vir`.
    - В [kprove/src/static_checks.kova](kprove/src/static_checks.kova) закрыт реальный пробел soundness: рекурсивный обход `StrBytes`, `StrLen`, `AsSlice`, `ArraySlice`, `BorrowedSlice` в проверках `//@ no_alloc` и `//@ effects` (ранее аллокация интерполяции внутри `.bytes()` могла проскальзывать мимо `no_alloc`).
    - Регрессионный тест `STRBYTES-001` добавлен в [kprove/test_vir6_review.sh](kprove/test_vir6_review.sh): **11/11 PASS**, `test_r5_r6_soundness.sh` **13/13 PASS**, корпус **136/136 PASS (`--no-cache`, 0 ложных доказательств)**.
  - **Три переиспользуемых верифицированных пакета в `libs/` + дедупликация `aq_pilot/core` + Batch Kova-4 (ABI v6, +17 продакшн-функций → 40 всего, 0 пересечений со всеми 89 открытыми тикетами Backlog):**
    - [libs/civil_time/](libs/civil_time/): григорианский календарь Ховарда Хиннанта (`civil_from_days`, `days_from_civil`, `days_in_month`, `weekday_from_days`), парсеры `YYYY-MM-DD` / `HH:MM` и перенос ночного окна (`is_minute_in_active_window`) — **`9/9 PROVED` (`221` VC Z3+cvc5, `certified=5`, `1/1` sanitize/release)**;
    - [libs/json_guard/](libs/json_guard/): канонизация десятичных JSON-лексем (`decimal_canon.kova`, 287 VC) + доказанные по RFC 8259 сканеры байтовых срезов (`json_lex.kova`: строки с проверкой `\uXXXX` и UTF-16 суррогатных пар, числа, литералы, пробелы) + итеративная проверка дубликатов ключей (`json_dups.kova`) — **`10/10 PROVED` (`504` VC Z3+cvc5, `certified=5`, `1/1` sanitize/release)**;
    - [libs/text_scan/](libs/text_scan/): UTF-8 stepping (`scan_util.kova`), детектор секретов `LB-105` и имена `CM-73` (`secret_shapes.kova`), branchless `| 32` + префиксный классификатор моделей `PV-3/PV-5` (`model_names.kova`) и распознаватель команд пробуждения `T-20/E-1` (`wake_commands.kova`) — **`48/48 PROVED` (`1 066` VC Z3+cvc5, `audit=1`, `certified=47`, `4/4` sanitize/release)**;
    - [aq_pilot/core/](aq_pilot/core/) подключил `libs/{civil_time,json_guard,text_scan}` через `[deps]` (удалены 5 дублирующихся `.kova`-файлов), добавлены `work_place.kova` (`AG-302`, `W-28`, `T-22`, `B-9`) и `library_limits.kova` (`LB-10`, `AG-33`/`AG-80`) — **`77/77 PROVED` (`1 074` VC Z3+cvc5, `certified=63`, `18/18` sanitize/release)**;
    - [rust_bridge/](rust_bridge/) поднят до **`AQ_BRIDGE_ABI_VERSION = 6`**: **`61/61 PROVED` (`506` VC Z3+cvc5, `audit=0`, `certified=61`)**, `12/12` Cargo release (`AQ_KOVA_PROVED=1`), `clippy -D warnings` (0 предупреждений), `test_b3_watch.sh` PASS (включая транзитивные `libs/*`), `aq_pilot` `14/14` sanitize PASS;
    - **Интеграция в `aq-kova-bridge-pilot` (`feat/kova-bridge-pilot`):** подключены `calendar.rs`, `work_place.rs`, `knowledge/text_limits.rs`, `agent_groups.rs`, `model_names.rs`, `wake_commands.rs` и `json_dups.rs` (без `serde_json` при `kova-bridge` ON!). Полный гейт: `check-file-limits` PASS, `check-boundaries` PASS, `Verus 5/5` PASS, `fmt` PASS, `clippy -D warnings` (OFF и ON) 0 предупреждений, `aq-core --test all` **906/906 OFF** и **912/912 ON** (`AQ_KOVA_PROVED=1 Z3+cvc5`);
    - **Честный релизный A/B и реальные находки профилирования:**
      - `civil_date` (450 000 вызовов): **Kova `16.84 мс` vs Rust `-O3` `24.89 мс` (`0.68×`, в `1.48×` быстрее через FFI!)**;
      - `is_about_model` (200 000 вызовов): переход на branchless `| 32` + префиксный фильтр ускорил Kova в **`2.86×`** (`47.94 мс → 16.76 мс`, 0 аллокаций), но в чистом Rust после исправления найденного нами двойного `to_lowercase()` (реальный баг в `model_names.rs`!) LLVM `memchr` NEON идёт за `9.43 мс` (`1.78×` против скалярного Kova) — дизассемблер `otool -tV` показал конкретную точку роста: сертификация `kova_proved` пока элидирует guards внутри `rust_bridge/kova_ffi`, но ещё не распространяет снятие проверок внутрь импортируемых библиотечных пакетов `libs/*` + у `model_names.kova` пока скалярный цикл без `u8x16` NEON.
- **Собственный компилятор с нуля** по-прежнему не планируется.

## 6. Работа нескольких агентов

1. Один поток владеет своими папками, каждый работает в `git worktree` (общий кеш Kova и `kprove`).
2. Поток E (`corpus/`) не смотрит в реализацию `kprove`, чтобы тесты оставались независимыми.
3. Перед написанием кода агент читает `kova doc` и `docs/contracts.md`.
4. Версия Kova закреплена (`0.3.1`, `cf2205dfa6ee`).
