# muos-device-lab

[English](README.md) | **Русский**

[![CI](https://github.com/websanya/muos-device-lab/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/websanya/muos-device-lab/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/websanya/muos-device-lab)](https://github.com/websanya/muos-device-lab/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Python: 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB)](pyproject.toml)

Нажимает кнопки, делает снимки экрана и запускает UI-тесты на живой консоли muOS по SSH.

CLI для удаленного E2E-тестирования портативных консолей с muOS через SSH, `evemu-event` и `screen.sh`.

Инструмент для авторов тем, мейнтейнеров портов и разработчиков muOS, которым нужны повторяемая навигация по UI, снимки экрана на реальном железе и автоматические проверки запуска и выхода без ручного обхода меню после каждого изменения.

## Что затрагивает на консоли

- Отправляет реальные нажатия кнопок через `evemu-event` на живую консоль.
- Запускает строки `cmd` из сценария от имени SSH-пользователя (обычно `root`) на устройстве.
- Пишет временные файлы в `/tmp` на устройстве и удаляет их после каждого запуска.
- Сам не пишет на SD-карты.
- Сценарии могут менять настройки или завершать запущенную игру, поэтому начинайте с известного экрана и сохраненной игры.

## Возможности

- Только стандартная библиотека Python 3.12+, без внешних зависимостей во время работы. Pillow необязателен и только ускоряет проверку PNG.
- Встроенные профили устройств, включая `rg40xx-h-supernova-2612` для muOS 2612 Supernova, `rg40xx-h-andromeda-2606` и прежнее имя `rg40xx-h` для 2601/2606, шаблон `rg35xx-plus` и свои JSON-профили.
- Защищенный SSH-транспорт через локальные `ssh` и `scp` с `BatchMode=yes`, `ConnectTimeout`, строгим экранированием `shlex.quote`, без `shell=True`, декодированием UTF-8 с заменой для не-UTF-8 вывода консоли и очисткой временных файлов в `/tmp` после каждого запуска.
- Декларативные JSON-сценарии, которые связывают шаги `press`, `combo`, `sleep`, `screenshot`, `assert_cmd`, `assert_nonblank`, `wait_for` и `ensure_awake`, с машиночитаемым отчетом `--json`.

## Перед запуском

- Python 3.12+ на машине, где запускается CLI.
- Включенный SSH на консоли muOS.
- Установленный SSH-ключ, например через `ssh-copy-id root@192.0.2.50`.
- Один ручной вход `ssh root@192.0.2.50`, чтобы `known_hosts` заполнился; `BatchMode=yes` не умеет спрашивать пароль или ключ хоста.
- Переменные окружения цели:
  - `MUOS_LAB_HOST`, адрес консоли, например `192.0.2.50`.
  - `MUOS_LAB_USER`, SSH-пользователь, обычно `root`.
  - `MUOS_LAB_PROFILE`, профиль устройства, например `rg40xx-h-supernova-2612`.
- `evemu-event` на консоли (наличие проверит `preflight`).
- Необязательный extra `[images]` добавляет `Pillow>=11.0` и ускоряет проверку PNG, например `pipx install "muos-device-lab[images] @ git+https://github.com/websanya/muos-device-lab@main"`.

## Быстрый старт

### 2612 Supernova и 2601/2606 Andromeda

| Профиль | Раскладка A/B | Прошивка |
| :--- | :--- | :--- |
| `rg40xx-h-supernova-2612` | `A=BTN_SOUTH, B=BTN_EAST` | muOS 2612 Supernova |
| `rg40xx-h-andromeda-2606` | `A=BTN_EAST, B=BTN_SOUTH` | muOS 2601/2606 Andromeda |
| `rg40xx-h` | `A=BTN_EAST, B=BTN_SOUTH` | Прежнее имя по умолчанию для 2601/2606 |
| `rg35xx-plus` | Проверить на устройстве | Шаблон; проверьте узел ввода и раскладку A/B |

`preflight`/`doctor`, `press`, `combo` и `run` читают `/opt/muos/config/system/version` и завершаются ошибкой при несовпадении раскладки A/B, если не передан `--skip-version-check`.

### Установка

```bash
pipx install git+https://github.com/websanya/muos-device-lab@main
```

Чтобы закрепить `v0.2.1`, замените `@main` на `@v0.2.1`; в этой версии используется `doctor`, нужен явный `--profile` в каждой команде и вывод `--json`, без проверки версии для `press`, `combo` и `run`.

`git clone` нужен только для папки `scenarios/` из репозитория или для разработки.

Укажите цель:

```bash
export MUOS_LAB_HOST=192.0.2.50
export MUOS_LAB_USER=root
export MUOS_LAB_PROFILE=rg40xx-h-supernova-2612
```

### Проверки без нажатий

```bash
muos-device-lab profiles
muos-device-lab preflight
muos-device-lab screenshot artifacts/main-menu.png
```

У `preflight` есть алиас `doctor`. Пример вывода:

```text
$ muos-device-lab preflight
[ ok ] ssh reachability (uname)
[ ok ] evemu-event present
[ ok ] input node /dev/muinput/h700-source
[ ok ] screen.sh executable (/opt/muos/script/web/screen.sh)
[ ok ] os-release present
[ ok ] muOS version: 2612.0_SUPERNOVA
[ ok ] board: rg40xx-h
[ ok ] /dev/fb0 holders: 1234 (muxlaunch)
[ ok ] device not idle/blank
doctor: all checks passed for profile rg40xx-h-supernova-2612
```

### Реальные нажатия

> Эти команды отправляют реальные нажатия на консоль. Сохраните игру и вернитесь в главное меню заранее.

```bash
muos-device-lab press A
muos-device-lab combo MENU START
```

### Сценарии

```bash
muos-device-lab run scenarios/menu-smoke.json --format json
```

У `--format json` есть алиас `--json`. `muos-device-lab preflight` (алиас `doctor`) проверяет живое устройство по SSH, а `muos-sd-doctor` (в разработке) проверяет SD-карты офлайн.

## Коды выхода

| Код | Значение |
| :--- | :--- |
| 0 | Проверка или сценарий прошли |
| 1 | Проваленная проверка или сценарий, несовпадение прошивки и профиля, или сбой SSH |
| 2 | Ошибка использования или входных данных |

## Встроенные профили

| Профиль | Узел ввода | Разрешение | Статус |
| :--- | :--- | :--- | :--- |
| `rg40xx-h-supernova-2612` | `/dev/muinput/h700-source` | `640x480` | Проверен на muOS 2612 Supernova |
| `rg40xx-h-andromeda-2606` | `/dev/muinput/h700-source` | `640x480` | Для muOS 2601/2606 Andromeda (прежняя раскладка A/B) |
| `rg40xx-h` | `/dev/muinput/h700-source` | `640x480` | Прежнее имя по умолчанию для 2601/2606 |
| `rg35xx-plus` | `/dev/input/event0` | `640x480` | Шаблон; проверьте узел ввода и раскладку A/B на устройстве |

Свой профиль передается через `--profile /path/to/custom-profile.json`.

## Проверки preflight

`preflight` (алиас `doctor`) проверяет доступность по SSH (`uname`), наличие `evemu-event`, узел ввода из профиля, исполняемый файл `screen.sh` и `/etc/os-release`. Сбой `uname` рано останавливает остальные проверки с понятным сообщением. Затем читается `/opt/muos/config/system/version` и имя платы, и проверка завершается ошибкой, если префикс версии и раскладка A/B профиля расходятся. Для 2612 и новее нужен `rg40xx-h-supernova-2612`, для 2601/2606 подходят `rg40xx-h` или `rg40xx-h-andromeda-2606`. Обход через `--skip-version-check`. Команда перечисляет процессы, удерживающие `/dev/fb0`, завершается ошибкой, когда `muxmessage` держит его вместе с фронтендом mux, и предупреждает при нескольких процессах. Также проверяется состояние простоя/погашения экрана (`/run/muos/idle_state`, `/tmp/mux_blank`) с предупреждением, когда консоль простаивает или экран погашен.

## Примеры своего профиля и сценария

Минимальный свой профиль:

```json
{
  "name": "my-handheld",
  "input_device": "/dev/input/event0",
  "resolution": [640, 480],
  "screen_cmd": "/opt/muos/script/web/screen.sh",
  "buttons": {
    "A": "BTN_SOUTH",
    "B": "BTN_EAST",
    "MENU": "BTN_MODE",
    "START": "BTN_START",
    "UP": "ABS_HAT0Y:-1"
  }
}
```

Минимальный сценарий:

```json
{"name": "quick", "steps": [
  {"type": "ensure_awake"},
  {"type": "press", "button": "A"},
  {"type": "wait_for", "cmd": ["pgrep", "-x", "muxplore"], "timeout": 5.0},
  {"type": "screenshot", "as": "explore"}
]}
```

Запуск через `--profile /path/to/custom-profile.json` и `run /path/to/scenario.json`.

## Шаги сценария

Сценарий описывается JSON-объектом с `name`, необязательным `output_dir`, необязательным `continue_on_failure` и непустым списком `steps`. Допустимые ключи верхнего уровня это `name`, `output_dir`, `continue_on_failure`, `steps`, `description` и `version`; неизвестные ключи отклоняются при загрузке. Неизвестные ключи шагов (например `stdout_regexp` с опечаткой) тоже отклоняются.

- `press`: одна логическая кнопка, необязательный `hold_delay`.
- `combo`: кнопки нажимаются одновременно, необязательный `hold_delay`.
- `sleep`: `seconds`, от 0 до 60.
- `screenshot`: `as` дает имя снимку; когда задан `output_dir`, отчет указывает на копию там.
- `assert_cmd`: разовая проверка удаленной команды с `exit_code` (число или список), `stdout_regex`, `stdout_not_regex` и `stdout_limit` (от 1 до 16384, по умолчанию 200). Регулярные выражения сопоставляются только со stdout.
- `assert_nonblank`: проверка структуры PNG и того, что снимок не однотонный, для именованного снимка или явного `path`.
- `wait_for`: как `assert_cmd`, но опрашивает до дедлайна. Ключи `cmd`, `exit_code`, `stdout_regex`, `stdout_not_regex`, `stdout_limit`, `timeout` (от 0.1 до 120.0, по умолчанию 10.0), `interval` (от 0.05 до 10.0, по умолчанию 0.25). В отчет входят число попыток и время.
- `ensure_awake`: проверяет состояние простоя/погашения muOS (`/run/muos/idle_state`, `/tmp/mux_blank`) и нажимает `button` (по умолчанию `B`), когда консоль простаивает или экран погашен, затем опрашивает до пробуждения. Шаг не ограничивается чтением и может отправить реальное нажатие. Ключи `button`, `timeout` (от 0.2 до 30.0, по умолчанию 3.0), `settle` (от 0.0 до 5.0, по умолчанию 0.2).

## Примеры сценариев

- [`scenarios/menu-smoke.json`](scenarios/menu-smoke.json)
  - Начальный экран: главное меню (`muxlaunch`), выделен пункт `Explore Content`, игра не запущена.
  - Побочные эффекты: пробуждение устройства, нажатия A и B, переключение переднего плана между `muxlaunch` и `muxplore`, снимки экрана в `output_dir`.
  - Пробуждает устройство, проверяет, что `muxlaunch` на переднем плане и `muxplore` отсутствует, делает снимок главного меню, нажимает A, ждет `muxplore` через `wait_for`, снимает Explore, нажимает B, ждет `muxlaunch` и проверяет, что `muxplore` отсутствует.
- [`scenarios/explore-navigation.json`](scenarios/explore-navigation.json)
  - Начальный экран: главное меню (`muxlaunch`), выделен пункт `Explore Content`.
  - Побочные эффекты: нажатия A, RIGHT и B, сравнительные снимки экрана.
  - Пробуждает устройство, открывает Explore через A, ждет `muxplore`, листает системы через RIGHT, делает сравнительные снимки, возвращается через B и ждет `muxlaunch`.
- [`scenarios/retroarch-launch-exit.json`](scenarios/retroarch-launch-exit.json)
  - Начальный экран: внутри Explore (`muxplore`), выделена запускаемая игра RetroArch, сохраненная игра, потому что выход может стоить прогресса.
  - Побочные эффекты: запуск RetroArch, выход через `MENU+START` дважды, изменение состояния внутри игры, снимки экрана, запись RetroArch сохранений или состояний на SD-карту.
  - Пробуждает устройство, запускает игру через A, ждет `retroarch` до 12 секунд, делает снимок в игре, выходит через `MENU+START` дважды, ждет выхода `retroarch` и возврата `muxplore` и снимает результат.
- [`scenarios/volume-observe.json`](scenarios/volume-observe.json)
  - Предусловия: запуск после загрузки, с остановленным воспроизведением и отключенными наушниками; читается встроенный выход, не внешние аудиовыходы.
  - Побочные эффекты: только чтение, без перезагрузки и смены настроек.
  - Читает заявленный и сохраненный уровень громкости muOS вместе с состоянием микшера ALSA `audiocodec` три раза на RG40XX H с Supernova 2612. Запускайте явно с `--json`. Сверяйте вывод с ожидаемой настройкой вручную; недоступный микшер, недоступная карта `audiocodec` или обрезанный вывод не могут подтвердить уровень громкости.

## Граница доверия

Сценарии исполняют произвольные команды в шелле от имени SSH-пользователя, обычно `root` на консоли. `assert_cmd` и `wait_for` принимают `cmd` строкой, которая передается в удаленный шелл без экранирования, или списком argv, например `["pgrep", "-x", "muxplore"]`, где аргументы экранируются шеллом. Строковый `cmd` превращает файл сценария в удаленный шелл-скрипт. Шаги снимков пишут PNG в локальный `output_dir`. Запускайте только те сценарии, которым доверяете.

## Снимки USB-хоста

`usb-snapshot` записывает состояние USB-хоста до подключения маломощного устройства с известным VID:PID, во время работы и после отключения. Отключите зарядку перед подключением периферии к OTG-порту, затем снимите фазы `before`, `connected` сразу, `connected` через 30 секунд и `after`. Сравнивайте JSON-отчеты; снимок сам по себе не показывает, пройден ли тест. Полный разбор фаз и статусов в [docs/usb.md](docs/usb.md) (на английском).

## Разработка

```bash
pip install -e ".[dev]"
pytest
ruff check src tests
mypy src
bandit -r src
```

## Другие проекты для muOS

| Проект | Что делает |
| :--- | :--- |
| [muos-neoretro](https://github.com/websanya/muos-neoretro) | Темные и светлые темы для всех 5 разрешений muOS |
| [muos-observer](https://github.com/websanya/muos-observer) | Локальный сервис учета времени в играх, карточек Wrapped и разряда во сне (Battery Lab) |
| [muos-theme-lint](https://github.com/websanya/muos-theme-lint) | Статический линтер для распакованных тем muOS (консоль не нужна) |
| [muos-device-lab](https://github.com/websanya/muos-device-lab) | Живая автоматизация UI, ввод и снимки экрана по SSH |
| [muos-sd-doctor](https://github.com/websanya/muos-sd-doctor) | Офлайн-диагностика раскладки SD и архивов (стадия проектирования) |

## Поддержка

Если проект экономит вам время, поддержите разработку на [Boosty](https://boosty.to/websanya).

## Лицензия

MIT. См. [LICENSE](LICENSE).
