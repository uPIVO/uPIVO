#!/usr/bin/env python3
"""CLI для автоматического однокомандного деплоя UPIVO на удалённый Ubuntu-сервер.

Использует только стандартную библиотеку Python 3.12.
Экспортирует целевую ревизию из Git (`git archive`) и передаёт её по SSH,
валидирует секреты локально, синхронизирует `/opt/upivo/.env` с правами `0600`,
поднимает стек `upivo-prod`, проверяет health-эндпоинты и выполняет автоматический
откат релиза при сбое без даунгрейда миграций БД.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

COMPOSE_PROJECT = "upivo-prod"
DEFAULT_ENV_FILE = ".env.prod"
DEFAULT_REMOTE_DIR = "/opt/upivo"
DEFAULT_HTTP_PORT = 8080
DEFAULT_SSH_PORT = 22
DEFAULT_REF = "origin/main"
DEFAULT_TIMEOUT = 120
RELEASES_TO_KEEP = 3

FORBIDDEN_HTTP_PORTS = frozenset({22, 443, 25565, 24454})
CONTROL_PLANE_KEYS = frozenset({"DEPLOY_HOST", "DEPLOY_SSH_KEY", "DEPLOY_DIR", "DEPLOY_PORT"})
ALLOWED_SAMESITE = frozenset({"lax", "strict", "none"})
TRUE_VALUES = frozenset({"true", "1", "yes", "on"})
FALSE_VALUES = frozenset({"false", "0", "no", "off"})

PROVIDER_KEY_MAP: dict[str, str] = {
    "openrouter": "LLM_API_KEY",
    "openai": "OPENAI_API_KEY",
    "typesafe": "TYPESAFE_API_KEY",
}

PLACEHOLDER_MARKERS = (
    "change-me",
    "changeme",
    "replace-me",
    "replaceme",
    "your-",
    "your_",
    "example",
    "placeholder",
    "todo",
    "xxx",
)

EXPLICIT_SECRET_KEYS = frozenset(
    {
        "POSTGRES_PASSWORD",
        "AUTH_TOKEN_SECRET",
        "TELEGRAM_API_HASH",
        "TELEGRAM_SESSION",
    }
)
SECRET_KEY_SUFFIXES = ("_API_KEY", "_SECRET", "_TOKEN", "_PASSWORD")

EXIT_OK = 0
EXIT_RUNTIME_ERROR = 1
EXIT_VALIDATION_ERROR = 2


class ValidationError(Exception):
    """Ошибка локальной валидации конфигурации или аргументов (код выхода 2)."""


class RuntimeDeployError(Exception):
    """Ошибка выполнения деплоя на сервере или по сети (код выхода 1)."""


@dataclasses.dataclass(frozen=True)
class DeployTarget:
    """Параметры SSH-подключения и целевой директории на сервере."""

    host: str
    ssh_port: int
    ssh_key: Path | None
    remote_dir: str
    http_port: int

    @property
    def host_address(self) -> str:
        """Возвращает IP или доменное имя сервера без префикса `user@`."""
        addr = self.host.split("@", 1)[-1]
        if addr.startswith("[") and addr.endswith("]"):
            return addr[1:-1]
        return addr

    @property
    def public_base_url(self) -> str:
        """Возвращает базовый публичный HTTP URL приложения."""
        addr = self.host_address
        if ":" in addr:
            addr = f"[{addr}]"
        return f"http://{addr}:{self.http_port}"


def is_secret_key(key: str) -> bool:
    """Проверяет, содержит ли переменная окружения секретное значение."""
    upper = key.upper()
    return upper in EXPLICIT_SECRET_KEYS or upper.endswith(SECRET_KEY_SUFFIXES)


def redact_secrets(text: str, env_values: dict[str, str]) -> str:
    """Заменяет все известные секретные значения в тексте на `***REDACTED***`."""
    if not text or not env_values:
        return text
    secrets = sorted(
        {val for key, val in env_values.items() if is_secret_key(key) and val},
        key=len,
        reverse=True,
    )
    redacted = text
    for secret in secrets:
        redacted = redacted.replace(secret, "***REDACTED***")
    return redacted


def _is_placeholder(value: str) -> bool:
    lowered = value.strip().lower()
    return any(marker in lowered for marker in PLACEHOLDER_MARKERS)


def _parse_bool(value: str) -> bool | None:
    lowered = value.strip().lower()
    if lowered in TRUE_VALUES:
        return True
    if lowered in FALSE_VALUES:
        return False
    return None


def parse_env_file(path: Path) -> dict[str, str]:
    """Разбирает `.env`-файл формата `KEY=VALUE` без исполнения shell-кода."""
    if not path.is_file():
        raise ValidationError(f"Файл конфигурации не найден: {path}")

    result: dict[str, str] = {}
    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            raise ValidationError(
                f"Некорректная строка {line_no} в {path.name}: ожидается формат KEY=VALUE"
            )
        key, raw_value = line.split("=", 1)
        key = key.strip()
        if not key or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ValidationError(
                f"Некорректное имя переменной в строке {line_no} файла {path.name}"
            )
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        result[key] = value
    return result


def strip_control_plane_keys(env_values: dict[str, str]) -> dict[str, str]:
    """Удаляет локальные переменные управления деплоем (`DEPLOY_*`) перед записью на сервер."""
    return {
        key: value
        for key, value in env_values.items()
        if key not in CONTROL_PLANE_KEYS and not key.startswith("DEPLOY_")
    }


def render_server_env(env_values: dict[str, str]) -> str:
    """Сериализует очищенные переменные окружения для `/opt/upivo/.env`."""
    cleaned = strip_control_plane_keys(env_values)
    lines: list[str] = []
    for key, value in cleaned.items():
        needs_quotes = any(ch in value for ch in (" ", "\t", "#", '"', "'", "\n"))
        if needs_quotes:
            escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            lines.append(f'{key}="{escaped}"')
        else:
            lines.append(f"{key}={value}")
    return "\n".join(lines) + "\n"


def validate_env(
    env_values: dict[str, str],
    *,
    cli_host: str | None = None,
    cli_key: str | None = None,
    cli_ssh_port: int | None = None,
) -> list[str]:
    """Проверяет профиль деплоя по правилам data-model.md без вывода секретных значений."""
    errors: list[str] = []

    # 1. Параметры подключения (control-plane)
    host = (cli_host or env_values.get("DEPLOY_HOST", "")).strip()
    if not host:
        errors.append("DEPLOY_HOST: не задан целевой SSH-хост (укажите в .env.prod или --host)")

    ssh_key_raw = (cli_key or env_values.get("DEPLOY_SSH_KEY", "")).strip()
    if ssh_key_raw:
        ssh_key_path = Path(ssh_key_raw).expanduser()
        if not ssh_key_path.is_file():
            errors.append(f"DEPLOY_SSH_KEY: файл SSH-ключа не найден ({ssh_key_raw})")

    ssh_port_raw = (
        str(cli_ssh_port)
        if cli_ssh_port is not None
        else env_values.get("DEPLOY_PORT", str(DEFAULT_SSH_PORT)).strip()
    )
    if ssh_port_raw:
        try:
            ssh_port = int(ssh_port_raw)
            if not (1 <= ssh_port <= 65535):
                raise ValueError
        except ValueError:
            errors.append("DEPLOY_PORT: порт SSH должен быть целым числом от 1 до 65535")

    # 2. Сеть и режим работы
    http_port_raw = env_values.get("HTTP_PORT", str(DEFAULT_HTTP_PORT)).strip()
    try:
        http_port = int(http_port_raw)
        if not (1 <= http_port <= 65535):
            errors.append("HTTP_PORT: порт должен быть целым числом от 1 до 65535")
        elif http_port in FORBIDDEN_HTTP_PORTS:
            forbidden_list = ", ".join(str(p) for p in sorted(FORBIDDEN_HTTP_PORTS))
            errors.append(
                f"HTTP_PORT: порт {http_port} зарезервирован на сервере "
                f"(запрещённые порты: {forbidden_list})"
            )
    except ValueError:
        errors.append("HTTP_PORT: порт должен быть целым числом от 1 до 65535")

    app_env = env_values.get("APP_ENV", "production").strip().lower() or "production"
    https_domain = env_values.get("DEPLOY_DOMAIN", "").strip()
    cookie_secure_raw = env_values.get("AUTH_COOKIE_SECURE", "").strip()
    cookie_secure = _parse_bool(cookie_secure_raw) if cookie_secure_raw else None

    if app_env != "development" and not https_domain:
        if cookie_secure is not False:
            errors.append(
                "AUTH_COOKIE_SECURE: в HTTP-режиме по IP (без HTTPS-домена) значение должно "
                "быть явно задано как false, иначе браузер отбросит HttpOnly cookie сессии"
            )
    elif cookie_secure_raw and cookie_secure is None:
        errors.append("AUTH_COOKIE_SECURE: ожидается логическое значение true или false")

    samesite = env_values.get("AUTH_COOKIE_SAMESITE", "lax").strip().lower()
    if samesite and samesite not in ALLOWED_SAMESITE:
        errors.append("AUTH_COOKIE_SAMESITE: допустимые значения — lax, strict или none")

    # 3. База данных и аутентификация
    for db_key in ("POSTGRES_DB", "POSTGRES_USER"):
        if not env_values.get(db_key, "").strip():
            errors.append(f"{db_key}: обязательное поле не заполнено")

    pg_password = env_values.get("POSTGRES_PASSWORD", "").strip()
    if not pg_password:
        errors.append("POSTGRES_PASSWORD: обязательный секрет не заполнен")
    elif pg_password.lower() == "upivo" or _is_placeholder(pg_password):
        errors.append(
            "POSTGRES_PASSWORD: нельзя использовать пароль по умолчанию или placeholder"
        )
    elif len(pg_password) < 12:
        errors.append("POSTGRES_PASSWORD: длина пароля должна быть не менее 12 символов")

    auth_secret = env_values.get("AUTH_TOKEN_SECRET", "").strip()
    if not auth_secret:
        errors.append("AUTH_TOKEN_SECRET: обязательный секрет не заполнен")
    elif _is_placeholder(auth_secret):
        errors.append("AUTH_TOKEN_SECRET: нельзя использовать placeholder-значение")
    elif len(auth_secret) < 32:
        errors.append("AUTH_TOKEN_SECRET: длина должна быть не менее 32 символов")

    # 4. Расписание фонового сбора
    for bool_key, default_val in (
        ("SCHEDULED_PIPELINE_ENABLED", "false"),
        ("SCHEDULED_PAID_AI_ENABLED", "true"),
    ):
        raw_bool = env_values.get(bool_key, default_val).strip()
        if _parse_bool(raw_bool) is None:
            errors.append(f"{bool_key}: ожидается логическое значение true или false")

    interval_raw = env_values.get("SCHEDULED_PIPELINE_INTERVAL_SECONDS", "1800").strip()
    try:
        if int(interval_raw) <= 0:
            raise ValueError
    except ValueError:
        errors.append("SCHEDULED_PIPELINE_INTERVAL_SECONDS: должно быть положительным целым числом")

    # 5. AI-провайдеры (динамически по активным ролям)
    provider_roles = (
        ("LLM_PROVIDER", env_values.get("LLM_PROVIDER", "openrouter")),
        ("IMPORTANCE_PROVIDER", env_values.get("IMPORTANCE_PROVIDER", "typesafe")),
        ("RELEVANCE_PROVIDER", env_values.get("RELEVANCE_PROVIDER", "typesafe")),
    )
    required_ai_keys: dict[str, list[str]] = {}
    for role_var, raw_provider in provider_roles:
        provider = raw_provider.strip().lower()
        if provider not in PROVIDER_KEY_MAP:
            allowed = ", ".join(sorted(PROVIDER_KEY_MAP))
            errors.append(
                f"{role_var}: неизвестный AI-провайдер '{provider}' (поддерживаются: {allowed})"
            )
            continue
        api_key_name = PROVIDER_KEY_MAP[provider]
        required_ai_keys.setdefault(api_key_name, []).append(f"{role_var}={provider}")

    for api_key_name, roles in required_ai_keys.items():
        api_key_val = env_values.get(api_key_name, "").strip()
        roles_desc = ", ".join(roles)
        if not api_key_val:
            errors.append(
                f"{api_key_name}: обязательный ключ для активного провайдера ({roles_desc})"
            )
        elif _is_placeholder(api_key_val):
            errors.append(
                f"{api_key_name}: нельзя использовать placeholder-значение ({roles_desc})"
            )

    # 6. Telegram (все 3 поля обязательны)
    tg_id = env_values.get("TELEGRAM_API_ID", "").strip()
    if not tg_id or _is_placeholder(tg_id):
        errors.append("TELEGRAM_API_ID: обязательное поле не заполнено")
    elif not tg_id.isdigit():
        errors.append("TELEGRAM_API_ID: должно содержать только цифры")

    for tg_secret in ("TELEGRAM_API_HASH", "TELEGRAM_SESSION"):
        val = env_values.get(tg_secret, "").strip()
        if not val or _is_placeholder(val):
            errors.append(f"{tg_secret}: обязательный секрет Telegram не заполнен")

    return errors


def resolve_target(
    env_values: dict[str, str],
    *,
    cli_host: str | None = None,
    cli_key: str | None = None,
    cli_ssh_port: int | None = None,
    cli_remote_dir: str | None = None,
) -> DeployTarget:
    """Формирует параметры подключения к серверу из CLI-флагов и `.env.prod`."""
    host = (cli_host or env_values.get("DEPLOY_HOST", "")).strip()
    if not host:
        raise ValidationError("Не задан SSH-хост: укажите DEPLOY_HOST в .env.prod или флаг --host")

    ssh_key_raw = (cli_key or env_values.get("DEPLOY_SSH_KEY", "")).strip()
    ssh_key = Path(ssh_key_raw).expanduser() if ssh_key_raw else None
    if ssh_key is not None and not ssh_key.is_file():
        raise ValidationError(f"Файл SSH-ключа не найден: {ssh_key}")

    ssh_port_raw = (
        str(cli_ssh_port)
        if cli_ssh_port is not None
        else env_values.get("DEPLOY_PORT", str(DEFAULT_SSH_PORT)).strip()
    )
    try:
        ssh_port = int(ssh_port_raw)
        if not (1 <= ssh_port <= 65535):
            raise ValueError
    except ValueError as exc:
        raise ValidationError("Порт SSH должен быть целым числом от 1 до 65535") from exc

    remote_dir = (cli_remote_dir or env_values.get("DEPLOY_DIR", DEFAULT_REMOTE_DIR)).strip()
    if not remote_dir or not remote_dir.startswith("/"):
        raise ValidationError("DEPLOY_DIR / --remote-dir должен быть абсолютным путём на сервере")

    http_port_raw = env_values.get("HTTP_PORT", str(DEFAULT_HTTP_PORT)).strip()
    try:
        http_port = int(http_port_raw)
    except ValueError as exc:
        raise ValidationError("HTTP_PORT должен быть целым числом") from exc

    return DeployTarget(
        host=host,
        ssh_port=ssh_port,
        ssh_key=ssh_key,
        remote_dir=remote_dir.rstrip("/") or "/",
        http_port=http_port,
    )


def _ssh_control_path() -> str:
    """Возвращает короткий приватный путь Unix-сокета для мультиплексирования SSH."""
    runtime_dir = Path(tempfile.gettempdir()) / f"upivo-ssh-{os.getuid()}"
    runtime_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    return str(runtime_dir / "%C")


def build_ssh_base_cmd(target: DeployTarget) -> list[str]:
    """Собирает базовую команду `ssh` с безопасными опциями и ControlMaster-мультиплексированием."""
    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=20",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        "ControlMaster=auto",
        "-o",
        f"ControlPath={_ssh_control_path()}",
        "-o",
        "ControlPersist=120s",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-p",
        str(target.ssh_port),
    ]
    if target.ssh_key is not None:
        cmd.extend(["-i", str(target.ssh_key)])
    cmd.append(target.host)
    return cmd


def run_ssh(
    target: DeployTarget,
    remote_cmd: str,
    *,
    input_bytes: bytes | None = None,
    env_secrets: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    """Выполняет команду на сервере по SSH с редактированием секретов в ошибках."""
    cmd = [*build_ssh_base_cmd(target), remote_cmd]
    proc = subprocess.run(cmd, input=input_bytes, capture_output=True)
    if check and proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        stdout = proc.stdout.decode("utf-8", errors="replace").strip()
        details = redact_secrets(stderr or stdout or "пустой вывод", env_secrets or {})
        raise RuntimeDeployError(f"Ошибка SSH-команды (код {proc.returncode}): {details}")
    return proc


def normalize_git_ref(ref: str, *, fetch: bool) -> str:
    """Нормализует `--ref main` в `origin/main` при включённом `git fetch`."""
    stripped = ref.strip()
    if fetch and stripped == "main":
        return "origin/main"
    return stripped


def is_main_ref(ref: str) -> bool:
    """Возвращает True только для удалённой продакшен-ветки `origin/main`."""
    return ref.strip() == "origin/main"


def confirm_non_main_ref(ref: str, short_sha: str, *, assume_yes: bool) -> bool:
    """Запрашивает подтверждение перед деплоем не-`main` ревизии (если не передан `--yes`)."""
    if is_main_ref(ref) or assume_yes:
        return True
    print(f"Внимание: выбран нестандартный ref '{ref}' (коммит {short_sha}), не являющийся main.")
    try:
        answer = input("Продолжить деплой этой ревизии на сервер? [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return answer in {"y", "yes", "д", "да"}


def resolve_git_ref(repo_root: Path, ref: str, *, fetch: bool) -> tuple[str, str]:
    """Обновляет origin (если нужно) и резолвит Git ref в `(full_sha, short_sha)`."""
    effective_ref = normalize_git_ref(ref, fetch=fetch)
    if fetch:
        fetch_proc = subprocess.run(
            ["git", "-C", str(repo_root), "fetch", "origin"],
            capture_output=True,
            text=True,
        )
        if fetch_proc.returncode != 0:
            err = fetch_proc.stderr.strip() or fetch_proc.stdout.strip()
            raise RuntimeDeployError(f"Не удалось выполнить `git fetch origin`: {err}")

    rev_proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--verify", f"{effective_ref}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    if rev_proc.returncode != 0:
        raise ValidationError(
            f"Не удалось найти Git-ревизию '{effective_ref}'. "
            "Проверьте имя ветки, тега или SHA коммита."
        )
    full_sha = rev_proc.stdout.strip()
    return full_sha, full_sha[:7]


def check_server_preflight(target: DeployTarget, env_secrets: dict[str, str]) -> str:
    """Проверяет SSH, права root/passwordless sudo и отсутствие конфликта порта на сервере.

    Возвращает префикс привилегий (`""` для root или `"sudo -n"`).
    """
    port = target.http_port
    script = f"""set -euo pipefail
if [ "$(id -u)" -eq 0 ]; then
  SUDO=""
elif sudo -n true 2>/dev/null; then
  SUDO="sudo -n"
else
  echo "PRIVILEGE_ERROR: требуется root или пользователь с passwordless sudo" >&2
  exit 11
fi

PORT_LISTENERS=$($SUDO ss -tlnp "sport = :{port}" 2>/dev/null | tail -n +2 || true)
if [ -n "$PORT_LISTENERS" ]; then
  UPIVO_OWNED=""
  if command -v docker >/dev/null 2>&1; then
    UPIVO_OWNED=$($SUDO docker ps \
      --filter "label=com.docker.compose.project={COMPOSE_PROJECT}" \
      --format '{{{{.Ports}}}}' 2>/dev/null | grep -E ":{port}->" || true)
  fi
  if [ -z "$UPIVO_OWNED" ]; then
    echo "PORT_CONFLICT: порт {port} уже занят сторонним процессом на сервере:" >&2
    echo "$PORT_LISTENERS" >&2
    exit 12
  fi
fi
echo "SUDO_PREFIX=$SUDO"
"""
    proc = run_ssh(target, "bash -s", input_bytes=script.encode("utf-8"), env_secrets=env_secrets)
    stdout = proc.stdout.decode("utf-8", errors="replace")
    for line in stdout.splitlines():
        if line.startswith("SUDO_PREFIX="):
            return line.split("=", 1)[1].strip()
    return ""


def bootstrap_server(target: DeployTarget, sudo_prefix: str, env_secrets: dict[str, str]) -> None:
    """Идемпотентно настраивает Docker Engine/Compose, UFW (если активен) и каталоги."""
    q_dir = shlex.quote(target.remote_dir)
    port = target.http_port
    sudo = f"{sudo_prefix} " if sudo_prefix else ""
    script = f"""set -euo pipefail
if ! command -v docker >/dev/null 2>&1 || ! {sudo}docker compose version >/dev/null 2>&1; then
  echo "Установка Docker Engine и плагина Docker Compose..."
  export DEBIAN_FRONTEND=noninteractive
  {sudo}apt-get update -qq
  {sudo}apt-get install -y -qq ca-certificates curl
  curl -fsSL https://get.docker.com | {sudo}sh
  {sudo}systemctl enable --now docker
fi

if command -v ufw >/dev/null 2>&1; then
  if {sudo}ufw status 2>/dev/null | grep -q "Status: active"; then
    {sudo}ufw allow {port}/tcp comment 'UPIVO HTTP' >/dev/null
    echo "UFW активен: правило allow {port}/tcp проверено."
  else
    echo "UFW неактивен: состояние брандмауэра не изменялось."
  fi
fi

{sudo}mkdir -p {q_dir}/releases
if [ -n "{sudo_prefix}" ]; then
  {sudo}chown -R "$(id -un):$(id -gn)" {q_dir}
fi
"""
    proc = run_ssh(target, "bash -s", input_bytes=script.encode("utf-8"), env_secrets=env_secrets)
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    if out:
        for line in out.splitlines():
            print(f"  [сервер] {redact_secrets(line, env_secrets)}")


def upload_server_env(
    target: DeployTarget,
    server_env_content: str,
    env_secrets: dict[str, str],
) -> None:
    """Атомарно записывает `/opt/upivo/.env` с правами `0600` через stdin по SSH."""
    body = (
        'set -euo pipefail; '
        'tmp=$(mktemp "$1/.env.tmp.XXXXXX"); '
        'trap \'rm -f "$tmp"\' EXIT; '
        'cat > "$tmp"; '
        'chmod 600 "$tmp"; '
        'mv "$tmp" "$1/.env"; '
        'trap - EXIT'
    )
    remote_cmd = f"bash -c {shlex.quote(body)} -- {shlex.quote(target.remote_dir)}"
    run_ssh(
        target,
        remote_cmd,
        input_bytes=server_env_content.encode("utf-8"),
        env_secrets=env_secrets,
    )


def get_last_healthy_release(target: DeployTarget, env_secrets: dict[str, str]) -> str | None:
    """Возвращает путь к последнему подтверждённо здоровому релизу или None."""
    q_dir = shlex.quote(target.remote_dir)
    script = (
        f"set -euo pipefail\n"
        f"MARKER={q_dir}/.last_healthy_release\n"
        f'if [ -f "$MARKER" ]; then\n'
        f'  rel=$(cat "$MARKER")\n'
        f'  if [ -n "$rel" ] && [ -d "$rel" ]; then\n'
        f'    printf "%s\\n" "$rel"\n'
        f"  fi\n"
        f"fi\n"
    )
    proc = run_ssh(target, "bash -s", input_bytes=script.encode("utf-8"), env_secrets=env_secrets)
    healthy_rel = proc.stdout.decode("utf-8", errors="replace").strip()
    return healthy_rel or None


def clear_failed_initial_current(target: DeployTarget, env_secrets: dict[str, str]) -> None:
    """Удаляет симлинк `current`, если самый первый деплой завершился ошибкой."""
    q_dir = shlex.quote(target.remote_dir)
    run_ssh(
        target,
        f"rm -f {q_dir}/current",
        env_secrets=env_secrets,
        check=False,
    )


def stream_release_archive(
    repo_root: Path,
    sha: str,
    target: DeployTarget,
    release_dir: str,
    env_secrets: dict[str, str],
) -> None:
    """Экспортирует точную ревизию через `git archive` и распаковывает её на сервере по SSH."""
    q_rel = shlex.quote(release_dir)
    archive_proc = subprocess.run(
        ["git", "-C", str(repo_root), "archive", "--format=tar", sha],
        capture_output=True,
    )
    if archive_proc.returncode != 0:
        err = archive_proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeDeployError(f"Не удалось собрать git archive для {sha}: {err}")

    remote_cmd = f"mkdir -p {q_rel} && tar -xf - -C {q_rel}"
    run_ssh(
        target,
        remote_cmd,
        input_bytes=archive_proc.stdout,
        env_secrets=env_secrets,
    )


def _release_tag_from_path(release_dir: str) -> str:
    """Извлекает тег Docker-образа из имени директории релиза."""
    name = Path(release_dir.rstrip("/")).name
    return name or "latest"


def _compose_cmd_prefix(
    remote_dir: str,
    sudo_prefix: str,
    *,
    release_tag: str = "latest",
) -> str:
    q_env = shlex.quote(f"{remote_dir}/.env")
    q_file = shlex.quote(f"{remote_dir}/current/docker-compose.prod.yml")
    q_tag = shlex.quote(release_tag)
    sudo = f"{sudo_prefix} " if sudo_prefix else ""
    return (
        f"{sudo}env UPIVO_ENV_FILE={q_env} UPIVO_RELEASE_TAG={q_tag} docker compose "
        f"-p {COMPOSE_PROJECT} -f {q_file} --env-file {q_env}"
    )


def activate_and_compose_up(
    target: DeployTarget,
    release_dir: str,
    sudo_prefix: str,
    env_secrets: dict[str, str],
    *,
    build: bool = True,
    rollback: bool = False,
) -> None:
    """Переключает симлинк `current` и поднимает стек `upivo-prod` с тегом релиза."""
    q_dir = shlex.quote(target.remote_dir)
    q_rel = shlex.quote(release_dir)
    release_tag = _release_tag_from_path(release_dir)
    compose = _compose_cmd_prefix(target.remote_dir, sudo_prefix, release_tag=release_tag)
    if rollback:
        # При откате поднимаем образы предыдущего релиза без повторного migrate / alembic downgrade
        up_cmds = (
            f"{compose} up -d postgres redis\n"
            f"{compose} up -d --no-deps --remove-orphans api worker beat web\n"
        )
    else:
        build_flag = "--build " if build else ""
        up_cmds = f"{compose} up -d {build_flag}--remove-orphans\n"
    script = f"set -euo pipefail\nln -sfn {q_rel} {q_dir}/current\n{up_cmds}"
    run_ssh(target, "bash -s", input_bytes=script.encode("utf-8"), env_secrets=env_secrets)


def capture_diagnostic_logs(
    target: DeployTarget,
    sudo_prefix: str,
    env_secrets: dict[str, str],
    *,
    release_tag: str = "latest",
) -> str:
    """Собирает статус контейнеров и последние логи стека для диагностики сбоя."""
    compose = _compose_cmd_prefix(target.remote_dir, sudo_prefix, release_tag=release_tag)
    script = f"""set +e
echo "--- Статус контейнеров ({COMPOSE_PROJECT}) ---"
{compose} ps -a
echo "--- Последние логи контейнеров ---"
{compose} logs --no-color --tail=60
"""
    proc = run_ssh(
        target,
        "bash -s",
        input_bytes=script.encode("utf-8"),
        env_secrets=env_secrets,
        check=False,
    )
    combined = proc.stdout.decode("utf-8", errors="replace") + proc.stderr.decode(
        "utf-8", errors="replace"
    )
    return redact_secrets(combined.strip(), env_secrets)


def check_endpoint(url: str, timeout: float = 5.0) -> tuple[bool, str]:
    """Проверяет HTTP-эндпоинт и возвращает `(ok, статус_строкой)`."""
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = getattr(resp, "status", resp.getcode())
            return (code == 200, f"HTTP {code}")
    except urllib.error.HTTPError as exc:
        return (False, f"HTTP {exc.code}")
    except Exception as exc:  # noqa: BLE001
        return (False, str(exc))


def wait_for_health(
    base_url: str,
    timeout: int,
    *,
    poll_interval: float = 3.0,
) -> tuple[bool, dict[str, str]]:
    """Ожидает HTTP 200 от `/`, `/health` и `/health/db` в пределах `timeout` секунд."""
    endpoints = ("/", "/health", "/health/db")
    deadline = time.monotonic() + max(timeout, 1)
    last_results: dict[str, str] = {}

    while True:
        all_ok = True
        for path in endpoints:
            ok, status = check_endpoint(f"{base_url}{path}")
            last_results[path] = status
            if not ok:
                all_ok = False
        if all_ok:
            return True, last_results
        if time.monotonic() >= deadline:
            return False, last_results
        time.sleep(poll_interval)


def rollback_release(
    target: DeployTarget,
    previous_release: str,
    sudo_prefix: str,
    env_secrets: dict[str, str],
) -> bool:
    """Откатывает симлинк `current` и контейнеры на образы предыдущего релиза без downgrade БД."""
    print(f"Выполняется автоматический откат на предыдущий релиз: {previous_release}")
    try:
        activate_and_compose_up(
            target,
            previous_release,
            sudo_prefix,
            env_secrets,
            build=False,
            rollback=True,
        )
        print("Автоматический откат выполнен (миграции БД не откатывались).")
        return True
    except RuntimeDeployError as exc:
        print(f"Ошибка при автоматическом откате: {exc}", file=sys.stderr)
        return False


def finalize_release(
    target: DeployTarget,
    new_release: str,
    previous_release: str | None,
    env_secrets: dict[str, str],
) -> None:
    """Фиксирует здоровый релиз, обновляет `previous` и удаляет старые релизы (оставляя 3)."""
    q_dir = shlex.quote(target.remote_dir)
    q_new = shlex.quote(new_release)
    prev_cmd = ""
    if previous_release and previous_release != new_release:
        q_prev = shlex.quote(previous_release)
        prev_cmd = f'ln -sfn {q_prev} "$REMOTE_DIR/previous"\n'

    script = f"""set -euo pipefail
REMOTE_DIR={q_dir}
KEEP_CURRENT={q_new}
{prev_cmd}printf '%s\\n' "$KEEP_CURRENT" > "$REMOTE_DIR/.last_healthy_release"
KEEP_PREV=""
if [ -L "$REMOTE_DIR/previous" ]; then
  KEEP_PREV=$(readlink -f "$REMOTE_DIR/previous" || true)
fi
mapfile -d '' -t dirs < <(
  find "$REMOTE_DIR/releases" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %p\\0' 2>/dev/null \\
    | sort -z -r -n \\
    | cut -z -d' ' -f2-
)
count=0
for dir in "${{dirs[@]}}"; do
  [ -n "$dir" ] || continue
  count=$((count + 1))
  if [ "$count" -le {RELEASES_TO_KEEP} ]; then
    continue
  fi
  if [ "$dir" = "$KEEP_CURRENT" ] || {{ [ -n "$KEEP_PREV" ] && [ "$dir" = "$KEEP_PREV" ]; }}; then
    continue
  fi
  rm -rf -- "$dir"
done
"""
    run_ssh(target, "bash -s", input_bytes=script.encode("utf-8"), env_secrets=env_secrets)


def cmd_status(target: DeployTarget, env_secrets: dict[str, str]) -> int:
    """Выводит текущий релиз, статус контейнеров и состояние health-эндпоинтов."""
    q_dir = shlex.quote(target.remote_dir)
    probe_script = f"""set -euo pipefail
REMOTE_DIR={q_dir}
if [ "$(id -u)" -eq 0 ]; then
  SUDO=""
elif sudo -n true 2>/dev/null; then
  SUDO="sudo -n"
else
  SUDO=""
fi
CURRENT="не установлен"
PREVIOUS="отсутствует"
RELEASE_TAG="latest"
if [ -L "$REMOTE_DIR/current" ]; then
  CURRENT=$(readlink -f "$REMOTE_DIR/current")
  RELEASE_TAG=$(basename "$CURRENT")
fi
if [ -L "$REMOTE_DIR/previous" ]; then
  PREVIOUS=$(readlink -f "$REMOTE_DIR/previous")
fi
echo "Текущий релиз: $CURRENT"
echo "Предыдущий релиз: $PREVIOUS"
if [ -f "$REMOTE_DIR/current/docker-compose.prod.yml" ] && [ -f "$REMOTE_DIR/.env" ]; then
  $SUDO env UPIVO_ENV_FILE="$REMOTE_DIR/.env" UPIVO_RELEASE_TAG="$RELEASE_TAG" \\
    docker compose \\
    -p {COMPOSE_PROJECT} \\
    -f "$REMOTE_DIR/current/docker-compose.prod.yml" \\
    --env-file "$REMOTE_DIR/.env" ps
else
  echo "Стек {COMPOSE_PROJECT} ещё не развёрнут в $REMOTE_DIR."
fi
"""
    proc = run_ssh(
        target,
        "bash -s",
        input_bytes=probe_script.encode("utf-8"),
        env_secrets=env_secrets,
    )
    print(redact_secrets(proc.stdout.decode("utf-8", errors="replace").strip(), env_secrets))
    print(f"Проверка эндпоинтов ({target.public_base_url}):")
    for path in ("/", "/health", "/health/db"):
        ok, status = check_endpoint(f"{target.public_base_url}{path}")
        marker = "OK" if ok else "FAIL"
        print(f"  [{marker}] {path}: {status}")
    return EXIT_OK


def cmd_stop(target: DeployTarget, env_secrets: dict[str, str]) -> int:
    """Останавливает контейнеры `upivo-prod` без удаления томов данных."""
    q_dir = shlex.quote(target.remote_dir)
    script = f"""set -euo pipefail
REMOTE_DIR={q_dir}
if [ "$(id -u)" -eq 0 ]; then
  SUDO=""
elif sudo -n true 2>/dev/null; then
  SUDO="sudo -n"
else
  echo "Требуется root или passwordless sudo для остановки контейнеров" >&2
  exit 1
fi
RELEASE_TAG="latest"
if [ -L "$REMOTE_DIR/current" ]; then
  RELEASE_TAG=$(basename "$(readlink -f "$REMOTE_DIR/current")")
fi
if [ -f "$REMOTE_DIR/current/docker-compose.prod.yml" ] && [ -f "$REMOTE_DIR/.env" ]; then
  $SUDO env UPIVO_ENV_FILE="$REMOTE_DIR/.env" UPIVO_RELEASE_TAG="$RELEASE_TAG" \\
    docker compose \\
    -p {COMPOSE_PROJECT} \\
    -f "$REMOTE_DIR/current/docker-compose.prod.yml" \\
    --env-file "$REMOTE_DIR/.env" down
  echo "Контейнеры {COMPOSE_PROJECT} остановлены. Тома postgres-data и media-data сохранены."
else
  echo "Стек {COMPOSE_PROJECT} не найден в $REMOTE_DIR."
fi
"""
    proc = run_ssh(target, "bash -s", input_bytes=script.encode("utf-8"), env_secrets=env_secrets)
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    if out:
        print(redact_secrets(out, env_secrets))
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    """Создаёт парсер аргументов командной строки по контракту cli-contract.md."""
    parser = argparse.ArgumentParser(
        prog="deploy.py",
        description=(
            "Однокомандный деплой UPIVO на удалённый Linux-сервер "
            "(изолированный стек upivo-prod, проверка секретов, health-check и автооткат)."
        ),
    )
    parser.add_argument(
        "--env-file",
        default=DEFAULT_ENV_FILE,
        help=f"Путь к локальному файлу окружения с секретами (по умолчанию: {DEFAULT_ENV_FILE}).",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Целевой SSH-хост в формате USER@IP (по умолчанию берётся из DEPLOY_HOST).",
    )
    parser.add_argument(
        "--key",
        default=None,
        help="Путь к приватному SSH-ключу (по умолчанию берётся из DEPLOY_SSH_KEY).",
    )
    parser.add_argument(
        "--ssh-port",
        type=int,
        default=None,
        help=f"Порт SSH на сервере (по умолчанию из DEPLOY_PORT или {DEFAULT_SSH_PORT}).",
    )
    parser.add_argument(
        "--remote-dir",
        default=None,
        help=f"Изолированная директория деплоя на сервере (по умолчанию {DEFAULT_REMOTE_DIR}).",
    )
    parser.add_argument(
        "--ref",
        default=DEFAULT_REF,
        help=(
            f"Git-ветка, тег или SHA коммита для деплоя (по умолчанию: {DEFAULT_REF}). "
            "Для не-main ревизий требуется подтверждение или флаг --yes."
        ),
    )
    parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="Пропустить интерактивное подтверждение при деплое не-main --ref.",
    )
    parser.add_argument(
        "--no-fetch",
        action="store_true",
        help="Не выполнять `git fetch origin` перед определением --ref.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help=f"Таймаут ожидания health-check в секундах (по умолчанию: {DEFAULT_TIMEOUT}).",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--status",
        action="store_true",
        help="Показать текущий релиз, статус контейнеров и проверку health без деплоя.",
    )
    mode_group.add_argument(
        "--stop",
        action="store_true",
        help="Остановить контейнеры upivo-prod на сервере, сохранив тома данных.",
    )
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Выполнить локальную проверку и вывести план шагов без подключения к серверу.",
    )
    return parser


def _find_repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def run_deploy(args: argparse.Namespace, *, repo_root: Path | None = None) -> int:
    """Основной сценарий выполнения CLI."""
    root = repo_root or _find_repo_root()
    env_path = Path(args.env_file).expanduser()

    # Для --status и --stop достаточно параметров подключения (без полной валидации секретов)
    if args.status or args.stop:
        env_values = parse_env_file(env_path) if env_path.is_file() else {}
        target = resolve_target(
            env_values,
            cli_host=args.host,
            cli_key=args.key,
            cli_ssh_port=args.ssh_port,
            cli_remote_dir=args.remote_dir,
        )
        if args.status:
            return cmd_status(target, env_values)
        return cmd_stop(target, env_values)

    # Полный локальный preflight
    env_values = parse_env_file(env_path)
    errors = validate_env(
        env_values,
        cli_host=args.host,
        cli_key=args.key,
        cli_ssh_port=args.ssh_port,
    )
    if errors:
        print("Локальная проверка конфигурации не пройдена:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return EXIT_VALIDATION_ERROR

    target = resolve_target(
        env_values,
        cli_host=args.host,
        cli_key=args.key,
        cli_ssh_port=args.ssh_port,
        cli_remote_dir=args.remote_dir,
    )

    effective_ref = normalize_git_ref(args.ref, fetch=not args.no_fetch)
    full_sha, short_sha = resolve_git_ref(root, effective_ref, fetch=not args.no_fetch)
    if not confirm_non_main_ref(effective_ref, short_sha, assume_yes=args.yes):
        print("Деплой отменён пользователем.", file=sys.stderr)
        return EXIT_VALIDATION_ERROR

    server_env_content = render_server_env(env_values)
    timestamp = dt.datetime.now(dt.UTC).strftime("%Y%m%d-%H%M%S")
    release_id = f"{timestamp}-{short_sha}"
    release_dir = f"{target.remote_dir}/releases/{release_id}"

    if args.dry_run:
        print("Режим --dry-run: локальная проверка успешно пройдена (сервер не изменялся).")
        print(f"  Ревизия: {effective_ref} -> {full_sha} ({short_sha})")
        print(f"  Сервер: {target.host} (SSH-порт {target.ssh_port})")
        print(f"  Директория релиза: {release_dir}")
        print(f"  Публичный URL: {target.public_base_url}")
        print("  План действий:")
        print("    1. Проверка SSH, прав root/sudo и отсутствия конфликта порта.")
        print("    2. Идемпотентная настройка Docker Engine/Compose и UFW (если активен).")
        print(f"    3. Атомарная загрузка {target.remote_dir}/.env (0600, без DEPLOY_*).")
        print(f"    4. Потоковая передача git archive {short_sha} в {release_dir}.")
        print(f"    5. Обновление {target.remote_dir}/current и запуск {COMPOSE_PROJECT}.")
        print(
            f"    6. Проверка /, /health, /health/db (таймаут {args.timeout}с) и очистка релизов."
        )
        return EXIT_OK

    print(f"[1/6] Проверка сервера {target.host} и порта {target.http_port}...")
    sudo_prefix = check_server_preflight(target, env_values)

    print("[2/6] Проверка окружения на сервере (Docker, Compose, UFW, директории)...")
    bootstrap_server(target, sudo_prefix, env_values)

    previous_release = get_last_healthy_release(target, env_values)

    print(f"[3/6] Атомарная загрузка {target.remote_dir}/.env (права 0600)...")
    upload_server_env(target, server_env_content, env_values)

    print(f"[4/6] Передача релиза {release_id} ({effective_ref}) на сервер...")
    stream_release_archive(root, full_sha, target, release_dir, env_values)

    print(f"[5/6] Сборка и запуск стека {COMPOSE_PROJECT}...")
    try:
        activate_and_compose_up(target, release_dir, sudo_prefix, env_values, build=True)
    except RuntimeDeployError as exc:
        print(f"Сбой при запуске стека: {exc}", file=sys.stderr)
        logs = capture_diagnostic_logs(target, sudo_prefix, env_values, release_tag=release_id)
        if logs:
            print(logs, file=sys.stderr)
        if previous_release:
            rollback_release(target, previous_release, sudo_prefix, env_values)
        else:
            clear_failed_initial_current(target, env_values)
        return EXIT_RUNTIME_ERROR

    print(
        f"[6/6] Проверка доступности {target.public_base_url} "
        f"(/, /health, /health/db; таймаут {args.timeout}с)..."
    )
    healthy, results = wait_for_health(target.public_base_url, args.timeout)
    if not healthy:
        print("Проверка health-check не пройдена:", file=sys.stderr)
        for path, status in results.items():
            print(f"  - {path}: {status}", file=sys.stderr)
        logs = capture_diagnostic_logs(target, sudo_prefix, env_values, release_tag=release_id)
        if logs:
            print(logs, file=sys.stderr)
        if previous_release:
            rollback_release(target, previous_release, sudo_prefix, env_values)
        else:
            clear_failed_initial_current(target, env_values)
        return EXIT_RUNTIME_ERROR

    finalize_release(target, release_dir, previous_release, env_values)
    print("Деплой успешно завершён.")
    print(f"  Ревизия: {effective_ref} ({short_sha})")
    print(f"  Релиз: {release_id}")
    print(f"  Публичный URL: {target.public_base_url}")
    for path, status in results.items():
        print(f"  [OK] {path}: {status}")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    """Точка входа CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run_deploy(args)
    except ValidationError as exc:
        print(f"Ошибка конфигурации: {exc}", file=sys.stderr)
        return EXIT_VALIDATION_ERROR
    except RuntimeDeployError as exc:
        print(f"Ошибка деплоя: {exc}", file=sys.stderr)
        return EXIT_RUNTIME_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
