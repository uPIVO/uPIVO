"""Unit-тесты для CLI автоматического деплоя `deploy/deploy.py` (без живого SSH)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_SCRIPT = REPO_ROOT / "deploy" / "deploy.py"


def _load_deploy_module():
    spec = importlib.util.spec_from_file_location("upivo_deploy", DEPLOY_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


deploy = _load_deploy_module()


def _valid_env(tmp_path: Path) -> dict[str, str]:
    ssh_key = tmp_path / "id_ed25519"
    ssh_key.write_text("dummy-key", encoding="utf-8")
    return {
        "DEPLOY_HOST": "root@45.128.119.128",
        "DEPLOY_SSH_KEY": str(ssh_key),
        "DEPLOY_DIR": "/opt/upivo",
        "DEPLOY_PORT": "22",
        "APP_ENV": "production",
        "HTTP_PORT": "8080",
        "AUTH_COOKIE_SECURE": "false",
        "AUTH_COOKIE_SAMESITE": "lax",
        "POSTGRES_DB": "upivo",
        "POSTGRES_USER": "upivo",
        "POSTGRES_PASSWORD": "S3cureDbPassword!2026",
        "AUTH_TOKEN_SECRET": "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
        "SCHEDULED_PIPELINE_ENABLED": "true",
        "SCHEDULED_PIPELINE_INTERVAL_SECONDS": "1800",
        "SCHEDULED_PAID_AI_ENABLED": "true",
        "LLM_PROVIDER": "openrouter",
        "LLM_API_KEY": "sk-or-secret-test-value-12345",
        "IMPORTANCE_PROVIDER": "typesafe",
        "RELEVANCE_PROVIDER": "typesafe",
        "TYPESAFE_API_KEY": "ts-secret-test-value-67890",
        "TELEGRAM_API_ID": "12345678",
        "TELEGRAM_API_HASH": "tg-hash-secret-abcdef123456",
        "TELEGRAM_SESSION": "tg-session-secret-xyz987654",
    }


def _write_env_file(path: Path, values: dict[str, str]) -> Path:
    content = "\n".join(f"{k}={v}" for k, v in values.items()) + "\n"
    path.write_text(content, encoding="utf-8")
    return path


def test_validate_env_accepts_valid_profile(tmp_path: Path) -> None:
    env = _valid_env(tmp_path)
    assert deploy.validate_env(env) == []


@pytest.mark.parametrize(
    ("field", "bad_value", "expected_key"),
    [
        ("POSTGRES_PASSWORD", "", "POSTGRES_PASSWORD"),
        ("POSTGRES_PASSWORD", "upivo", "POSTGRES_PASSWORD"),
        ("POSTGRES_PASSWORD", "change-me-strong-password", "POSTGRES_PASSWORD"),
        ("POSTGRES_PASSWORD", "short123", "POSTGRES_PASSWORD"),
        ("AUTH_TOKEN_SECRET", "", "AUTH_TOKEN_SECRET"),
        ("AUTH_TOKEN_SECRET", "too-short-secret-value", "AUTH_TOKEN_SECRET"),
        ("AUTH_TOKEN_SECRET", "replace-me-with-at-least-32-chars-random", "AUTH_TOKEN_SECRET"),
        ("AUTH_COOKIE_SECURE", "true", "AUTH_COOKIE_SECURE"),
        ("AUTH_COOKIE_SECURE", "", "AUTH_COOKIE_SECURE"),
        ("HTTP_PORT", "443", "HTTP_PORT"),
        ("HTTP_PORT", "22", "HTTP_PORT"),
        ("HTTP_PORT", "25565", "HTTP_PORT"),
        ("HTTP_PORT", "24454", "HTTP_PORT"),
        ("TELEGRAM_API_ID", "not-a-number", "TELEGRAM_API_ID"),
        ("TELEGRAM_API_HASH", "", "TELEGRAM_API_HASH"),
        ("TELEGRAM_SESSION", "", "TELEGRAM_SESSION"),
    ],
)
def test_validate_env_rejects_invalid_fields_without_leaking_values(
    tmp_path: Path,
    field: str,
    bad_value: str,
    expected_key: str,
) -> None:
    env = _valid_env(tmp_path)
    env[field] = bad_value
    errors = deploy.validate_env(env)
    joined = "\n".join(errors)
    assert expected_key in joined
    if bad_value and deploy.is_secret_key(field):
        assert bad_value not in joined


def test_validate_env_enforces_dynamic_ai_provider_keys(tmp_path: Path) -> None:
    env = _valid_env(tmp_path)
    env["IMPORTANCE_PROVIDER"] = "openai"
    env["OPENAI_API_KEY"] = ""
    errors = deploy.validate_env(env)
    assert any("OPENAI_API_KEY" in err for err in errors)

    env["OPENAI_API_KEY"] = "sk-openai-real-key-value"
    assert deploy.validate_env(env) == []

    env["RELEVANCE_PROVIDER"] = "unknown-vendor"
    errors_unknown = deploy.validate_env(env)
    assert any("RELEVANCE_PROVIDER" in err for err in errors_unknown)


def test_secret_redaction_removes_all_secret_values(tmp_path: Path) -> None:
    env = _valid_env(tmp_path)
    raw_log = (
        f"db={env['POSTGRES_PASSWORD']} "
        f"auth={env['AUTH_TOKEN_SECRET']} "
        f"llm={env['LLM_API_KEY']} "
        f"tg={env['TELEGRAM_SESSION']} "
        f"host={env['DEPLOY_HOST']}"
    )
    redacted = deploy.redact_secrets(raw_log, env)
    for secret_key in ("POSTGRES_PASSWORD", "AUTH_TOKEN_SECRET", "LLM_API_KEY", "TELEGRAM_SESSION"):
        assert env[secret_key] not in redacted
    assert "***REDACTED***" in redacted
    assert env["DEPLOY_HOST"] in redacted


def test_strip_control_plane_keys_excludes_deploy_vars(tmp_path: Path) -> None:
    env = _valid_env(tmp_path)
    env["DEPLOY_EXTRA"] = "local-only"
    rendered = deploy.render_server_env(env)
    assert "DEPLOY_HOST=" not in rendered
    assert "DEPLOY_SSH_KEY=" not in rendered
    assert "DEPLOY_DIR=" not in rendered
    assert "DEPLOY_PORT=" not in rendered
    assert "DEPLOY_EXTRA=" not in rendered
    assert "HTTP_PORT=8080" in rendered
    assert "POSTGRES_DB=upivo" in rendered


def test_non_main_ref_requires_confirmation_unless_yes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("builtins.input", lambda _: "n")
    assert deploy.confirm_non_main_ref("origin/main", "abc1234", assume_yes=False) is True
    assert deploy.confirm_non_main_ref("feat/test", "abc1234", assume_yes=False) is False
    assert deploy.confirm_non_main_ref("feat/test", "abc1234", assume_yes=True) is True

    monkeypatch.setattr("builtins.input", lambda _: "y")
    assert deploy.confirm_non_main_ref("feat/test", "abc1234", assume_yes=False) is True


def test_dry_run_validates_locally_without_ssh_and_hides_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    env = _valid_env(tmp_path)
    env_file = _write_env_file(tmp_path / ".env.prod", env)

    monkeypatch.setattr(
        deploy,
        "resolve_git_ref",
        lambda repo_root, ref, fetch: ("abcdef1234567890abcdef1234567890abcdef12", "abcdef1"),
    )

    def _forbid_ssh(*args, **kwargs):
        raise AssertionError("SSH не должен вызываться в режиме --dry-run")

    monkeypatch.setattr(deploy, "run_ssh", _forbid_ssh)

    rc = deploy.main(["--env-file", str(env_file), "--dry-run", "--no-fetch"])
    captured = capsys.readouterr()
    assert rc == 0
    assert "Режим --dry-run" in captured.out
    assert "abcdef1" in captured.out
    for key in ("POSTGRES_PASSWORD", "AUTH_TOKEN_SECRET", "LLM_API_KEY", "TELEGRAM_SESSION"):
        assert env[key] not in captured.out
        assert env[key] not in captured.err


def test_upload_server_env_streams_via_stdin_with_atomic_chmod_600(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = _valid_env(tmp_path)
    target = deploy.resolve_target(env)
    recorded: dict[str, object] = {}

    def _fake_run(cmd, *, input=None, capture_output=True):
        recorded["cmd"] = cmd
        recorded["input"] = input
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    server_env = deploy.render_server_env(env)
    deploy.upload_server_env(target, server_env, env)

    cmd_str = " ".join(recorded["cmd"])
    assert "mktemp" in cmd_str
    assert "chmod 600" in cmd_str
    assert "mv " in cmd_str
    assert env["POSTGRES_PASSWORD"] not in cmd_str
    assert env["AUTH_TOKEN_SECRET"] not in cmd_str
    assert isinstance(recorded["input"], bytes)
    assert f"POSTGRES_PASSWORD={env['POSTGRES_PASSWORD']}".encode() in recorded["input"]


def test_healthcheck_failure_triggers_auto_rollback_and_exits_nonzero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    env = _valid_env(tmp_path)
    env_file = _write_env_file(tmp_path / ".env.prod", env)
    prev_release = "/opt/upivo/releases/20261212-120000-1111111"
    rollback_calls: list[tuple[str, bool]] = []

    monkeypatch.setattr(
        deploy,
        "resolve_git_ref",
        lambda repo_root, ref, fetch: ("2222222222222222222222222222222222222222", "2222222"),
    )
    monkeypatch.setattr(deploy, "check_server_preflight", lambda target, secrets: "")
    monkeypatch.setattr(deploy, "bootstrap_server", lambda target, sudo, secrets: None)
    monkeypatch.setattr(deploy, "get_current_release", lambda target, secrets: prev_release)
    monkeypatch.setattr(deploy, "upload_server_env", lambda target, content, secrets: None)
    monkeypatch.setattr(
        deploy, "stream_release_archive", lambda root, sha, target, rel, secrets: None
    )

    def _fake_activate(target, release_dir, sudo_prefix, env_secrets, *, build=True):
        if not build:
            rollback_calls.append((release_dir, build))

    monkeypatch.setattr(deploy, "activate_and_compose_up", _fake_activate)
    monkeypatch.setattr(
        deploy,
        "wait_for_health",
        lambda base_url, timeout: (
            False,
            {"/": "HTTP 200", "/health": "HTTP 502", "/health/db": "HTTP 502"},
        ),
    )
    monkeypatch.setattr(
        deploy,
        "capture_diagnostic_logs",
        lambda target, sudo, secrets: "api exited with code 1",
    )

    rc = deploy.main(["--env-file", str(env_file), "--no-fetch", "--timeout", "5"])
    captured = capsys.readouterr()
    assert rc == 1
    assert rollback_calls == [(prev_release, False)]
    assert "Проверка health-check не пройдена" in captured.err
    assert "api exited with code 1" in captured.err
    assert "Автоматический откат выполнен" in captured.out


def test_stop_mode_preserves_volumes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = _valid_env(tmp_path)
    env_file = _write_env_file(tmp_path / ".env.prod", env)
    captured_scripts: list[str] = []

    def _fake_run_ssh(target, remote_cmd, *, input_bytes=None, env_secrets=None, check=True):
        if input_bytes:
            captured_scripts.append(input_bytes.decode("utf-8"))
        return subprocess.CompletedProcess(["ssh"], 0, stdout=b"ok", stderr=b"")

    monkeypatch.setattr(deploy, "run_ssh", _fake_run_ssh)
    rc = deploy.main(["--env-file", str(env_file), "--stop"])
    assert rc == 0
    assert len(captured_scripts) == 1
    script = captured_scripts[0]
    normalized = " ".join(script.replace("\\\n", " ").split())
    assert "docker compose -p upivo-prod" in normalized
    assert " down" in normalized
    assert "down -v" not in normalized
    assert "--volumes" not in normalized
