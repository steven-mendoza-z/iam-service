#!/usr/bin/env python3
"""Build a temporary production configuration bundle from GitHub environment inputs."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from email.utils import parseaddr
from pathlib import Path
from urllib.parse import urlparse


def required(name: str) -> str:
    value = os.environ.get(name)
    if value is None:
        config_file = os.environ.get("IAM_DEPLOYMENT_CONFIG_FILE")
        raw_config = (
            Path(config_file).read_text(encoding="utf-8")
            if config_file
            else os.environ.get("IAM_DEPLOYMENT_CONFIG_JSON", "{}")
        )
        try:
            config = json.loads(raw_config)
        except json.JSONDecodeError as exc:
            raise ValueError("IAM_DEPLOYMENT_CONFIG_JSON must be valid JSON") from exc
        if not isinstance(config, dict):
            raise ValueError("IAM_DEPLOYMENT_CONFIG_JSON must be a JSON object")
        value = config.get(name, "")
    if not value:
        raise ValueError(f"Missing required GitHub Production input: {name}")
    if "\x00" in value or "\r" in value:
        raise ValueError(f"Invalid control character in GitHub Production input: {name}")
    return value


def scalar(name: str) -> str:
    value = required(name)
    if "\n" in value:
        raise ValueError(f"Newlines are not allowed in GitHub Production input: {name}")
    return value


def compose_quote(value: str) -> str:
    # Compose's single-quoted .env syntax keeps interpolation and comment characters literal.
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def write_env(path: Path, values: dict[str, str], *, compose: bool) -> None:
    lines = []
    for name, value in values.items():
        if "\n" in value or "\r" in value or "\x00" in value:
            raise ValueError(f"Newlines and control characters are not allowed in {name}")
        lines.append(f"{name}={compose_quote(value) if compose else value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    path.chmod(0o600)


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: build_production_bundle.py OUTPUT_DIRECTORY", file=sys.stderr)
        return 2

    output = Path(sys.argv[1])
    if output.exists():
        shutil.rmtree(output)
    secrets_dir = output / "secrets"
    public_dir = output / "jwt-public"
    secrets_dir.mkdir(parents=True)
    public_dir.mkdir(parents=True)

    config_dir = (
        scalar("IAM_CONFIG_DIR")
        if os.environ.get("IAM_CONFIG_DIR")
        else "/etc/iam-service"
    )
    if not re.fullmatch(r"/etc/[A-Za-z0-9_./-]+", config_dir) or ".." in config_dir.split("/"):
        raise ValueError("IAM_CONFIG_DIR must be a safe absolute path under /etc")
    deployment_id = (
        scalar("IAM_DEPLOYMENT_ID")
        if os.environ.get("IAM_DEPLOYMENT_ID")
        else "iam-service"
    )
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,48}", deployment_id):
        raise ValueError("IAM_DEPLOYMENT_ID must be a lowercase deployment identifier")
    compose_project = (
        scalar("COMPOSE_PROJECT_NAME")
        if os.environ.get("COMPOSE_PROJECT_NAME")
        else deployment_id
    )
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", compose_project):
        raise ValueError("COMPOSE_PROJECT_NAME must be a lowercase Compose project name")
    image_tag = scalar("IAM_IMAGE_TAG") if os.environ.get("IAM_IMAGE_TAG") else "latest"
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", image_tag):
        raise ValueError("IAM_IMAGE_TAG contains invalid characters")
    deploy_path = scalar("DEPLOY_PATH")
    release_layout = os.environ.get("IAM_RELEASE_LAYOUT") == "true"
    backup_compose_directory = f"{deploy_path}/current" if release_layout else deploy_path

    variables = {
        "POSTGRES_DB": scalar("POSTGRES_DB"),
        "POSTGRES_USER": scalar("POSTGRES_USER"),
        "DJANGO_ALLOWED_HOSTS": scalar("DJANGO_ALLOWED_HOSTS"),
        "APP_BACKEND_NETWORK": scalar("APP_BACKEND_NETWORK"),
        "DJANGO_CSRF_TRUSTED_ORIGINS": scalar("DJANGO_CSRF_TRUSTED_ORIGINS"),
        "IAM_JWT_ISSUER": scalar("IAM_JWT_ISSUER"),
        "IAM_JWT_ACTIVE_KID": scalar("IAM_JWT_ACTIVE_KID"),
        "IAM_GATEWAY_EVENT_TIMEOUT_SECONDS": scalar("IAM_GATEWAY_EVENT_TIMEOUT_SECONDS"),
        "IAM_GOOGLE_CLIENT_ID": scalar("IAM_GOOGLE_CLIENT_ID"),
        "IAM_GOOGLE_CALLBACK_URL": scalar("IAM_GOOGLE_CALLBACK_URL"),
        "EMAIL_HOST": scalar("EMAIL_HOST"),
        "EMAIL_PORT": scalar("EMAIL_PORT"),
        "EMAIL_HOST_USER": scalar("EMAIL_HOST_USER"),
        "EMAIL_USE_TLS": scalar("EMAIL_USE_TLS"),
        "EMAIL_USE_SSL": scalar("EMAIL_USE_SSL"),
        "EMAIL_TIMEOUT": scalar("EMAIL_TIMEOUT"),
        "DEFAULT_FROM_EMAIL": scalar("DEFAULT_FROM_EMAIL"),
        "SECURE_HSTS_SECONDS": scalar("SECURE_HSTS_SECONDS"),
        "IAM_JWT_PUBLIC_KEYS_HOST_DIR": f"{config_dir}/jwt-public",
        "IAM_POSTGRES_PASSWORD_FILE": f"{config_dir}/secrets/postgres_password",
        "IAM_DJANGO_SECRET_KEY_FILE": f"{config_dir}/secrets/django_secret_key",
        "IAM_JWT_PRIVATE_KEY_FILE": f"{config_dir}/secrets/iam_jwt_private_key",
        "IAM_OAUTH_ENCRYPTION_KEY_FILE": f"{config_dir}/secrets/iam_oauth_encryption_key",
        "IAM_GATEWAY_EVENT_SECRET_FILE": f"{config_dir}/secrets/iam_gateway_event_secret",
        "IAM_SMTP_PASSWORD_FILE": f"{config_dir}/secrets/iam_smtp_password",
        "IAM_GOOGLE_CLIENT_SECRET_FILE": f"{config_dir}/secrets/iam_google_client_secret",
    }
    password = scalar("POSTGRES_PASSWORD")
    if len(password) < 24:
        raise ValueError("POSTGRES_PASSWORD must be at least 24 characters")
    variables["POSTGRES_PASSWORD"] = password
    variables["IAM_IMAGE_TAG"] = image_tag

    issuer = urlparse(variables["IAM_JWT_ISSUER"])
    callback = urlparse(variables["IAM_GOOGLE_CALLBACK_URL"])
    if issuer.scheme != "https" or not issuer.netloc:
        raise ValueError("IAM_JWT_ISSUER must be an HTTPS URL")
    if callback.scheme != "https" or not callback.netloc:
        raise ValueError("IAM_GOOGLE_CALLBACK_URL must be an HTTPS URL")
    if variables["EMAIL_USE_TLS"].lower() not in {"true", "false"}:
        raise ValueError("EMAIL_USE_TLS must be true or false")
    if variables["EMAIL_USE_SSL"].lower() not in {"true", "false"}:
        raise ValueError("EMAIL_USE_SSL must be true or false")
    for name in ("EMAIL_PORT", "EMAIL_TIMEOUT", "SECURE_HSTS_SECONDS"):
        if not variables[name].isdigit():
            raise ValueError(f"{name} must be a non-negative integer")
    if not 1 <= int(variables["EMAIL_PORT"]) <= 65535:
        raise ValueError("EMAIL_PORT must be between 1 and 65535")
    if not 1 <= int(variables["EMAIL_TIMEOUT"]):
        raise ValueError("EMAIL_TIMEOUT must be positive")
    email = variables["DEFAULT_FROM_EMAIL"]
    if "@" not in parseaddr(email)[1]:
        raise ValueError("DEFAULT_FROM_EMAIL must contain a valid sender address")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", variables["APP_BACKEND_NETWORK"]):
        raise ValueError("APP_BACKEND_NETWORK contains invalid characters")
    if not variables["IAM_GATEWAY_EVENT_TIMEOUT_SECONDS"].isdigit():
        raise ValueError("IAM_GATEWAY_EVENT_TIMEOUT_SECONDS must be a positive integer")
    if int(variables["IAM_GATEWAY_EVENT_TIMEOUT_SECONDS"]) < 1:
        raise ValueError("IAM_GATEWAY_EVENT_TIMEOUT_SECONDS must be positive")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", variables["IAM_JWT_ACTIVE_KID"]):
        raise ValueError("IAM_JWT_ACTIVE_KID contains invalid characters")

    jwt_keys = json.loads(required("IAM_JWT_PUBLIC_KEYS_JSON"))
    if not isinstance(jwt_keys, dict) or variables["IAM_JWT_ACTIVE_KID"] not in jwt_keys:
        raise ValueError("IAM_JWT_PUBLIC_KEYS_JSON must include the active kid")
    for kid, pem in jwt_keys.items():
        if not isinstance(kid, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", kid):
            raise ValueError("IAM_JWT_PUBLIC_KEYS_JSON has an invalid kid")
        if not isinstance(pem, str) or "BEGIN PUBLIC KEY" not in pem or "END PUBLIC KEY" not in pem:
            raise ValueError(f"IAM_JWT_PUBLIC_KEYS_JSON has invalid PEM for kid {kid}")
        (public_dir / f"{kid}.pem").write_text(pem.rstrip() + "\n", encoding="utf-8")

    if scalar("DEPLOY_USER") != "iam-deploy":
        raise ValueError("DEPLOY_USER must be iam-deploy to run the configured backup service")

    secret_inputs = {
        "postgres_password": "POSTGRES_PASSWORD",
        "django_secret_key": "DJANGO_SECRET_KEY",
        "iam_jwt_private_key": "IAM_JWT_PRIVATE_KEY",
        "iam_oauth_encryption_key": "IAM_OAUTH_ENCRYPTION_KEY",
        "iam_gateway_event_secret": "IAM_GATEWAY_EVENT_SECRET",
        "iam_smtp_password": "EMAIL_HOST_PASSWORD",
        "iam_google_client_secret": "IAM_GOOGLE_CLIENT_SECRET",
    }
    for filename, env_name in secret_inputs.items():
        value = required(env_name)
        if filename == "iam_jwt_private_key" and "PRIVATE KEY" not in value:
            raise ValueError("IAM_JWT_PRIVATE_KEY must contain a PEM private key")
        if filename == "iam_gateway_event_secret" and len(value) < 32:
            raise ValueError("IAM_GATEWAY_EVENT_SECRET must contain at least 32 characters")
        (secrets_dir / filename).write_text(value.rstrip("\n") + "\n", encoding="utf-8")

    active_private = subprocess.run(
        ["openssl", "pkey", "-pubout", "-outform", "DER"],
        input=(secrets_dir / "iam_jwt_private_key").read_bytes(),
        capture_output=True,
        check=False,
    )
    active_public = subprocess.run(
        ["openssl", "pkey", "-pubin", "-outform", "DER"],
        input=(public_dir / f"{variables['IAM_JWT_ACTIVE_KID']}.pem").read_bytes(),
        capture_output=True,
        check=False,
    )
    if active_private.returncode or active_public.returncode:
        raise ValueError("JWT private/public key input is not valid PEM")
    if active_private.stdout != active_public.stdout:
        raise ValueError("IAM_JWT_PRIVATE_KEY does not match the public key for the active kid")

    write_env(output / "compose.env", variables, compose=True)

    backup_names = (
        "BACKUP_EXECUTION_MODE",
        "BACKUP_PROJECT",
        "BACKUP_DATABASES",
        "BACKUP_DB_IAM_SERVICE",
        "BACKUP_DB_IAM_NAME",
        "BACKUP_DB_IAM_USER",
        "BACKUP_DB_IAM_PASSWORD_ENV",
        "BACKUP_DIR",
        "BACKUP_STORAGE_PROVIDER",
        "BACKUP_STORAGE_BUCKET",
        "BACKUP_STORAGE_PREFIX",
        "R2_ENDPOINT_URL",
        "BACKUP_COMPOSE_DIRECTORY",
        "BACKUP_COMPOSE_FILE",
        "BACKUP_COMPOSE_ENV_FILE",
    )
    backup = {name: scalar(name) for name in backup_names}
    backup["BACKUP_LOCK_FILE"] = f"{backup['BACKUP_DIR']}/.backup-sys.run.lock"
    if backup["BACKUP_COMPOSE_DIRECTORY"] != backup_compose_directory:
        raise ValueError("BACKUP_COMPOSE_DIRECTORY must match the active IAM source path")
    if backup["BACKUP_COMPOSE_ENV_FILE"] != f"{config_dir}/compose.env":
        raise ValueError("BACKUP_COMPOSE_ENV_FILE must point to IAM_CONFIG_DIR/compose.env")
    if backup["BACKUP_DB_IAM_PASSWORD_ENV"] != "POSTGRES_PASSWORD":
        raise ValueError("BACKUP_DB_IAM_PASSWORD_ENV must be POSTGRES_PASSWORD")
    expected_backup_values = {
        "BACKUP_EXECUTION_MODE": "docker-compose",
        "BACKUP_PROJECT": compose_project,
        "BACKUP_DATABASES": "iam",
        "BACKUP_DB_IAM_SERVICE": "db",
        "BACKUP_DB_IAM_NAME": variables["POSTGRES_DB"],
        "BACKUP_DB_IAM_USER": variables["POSTGRES_USER"],
        "BACKUP_STORAGE_PROVIDER": "r2",
        "BACKUP_COMPOSE_FILE": "docker-compose.production.yml",
    }
    for name, expected in expected_backup_values.items():
        if backup[name] != expected:
            raise ValueError(f"{name} must be {expected} for this Compose deployment")
    r2_endpoint = urlparse(backup["R2_ENDPOINT_URL"])
    if r2_endpoint.scheme != "https" or not r2_endpoint.netloc:
        raise ValueError("R2_ENDPOINT_URL must be an HTTPS URL")
    backup.update(
        AWS_ACCESS_KEY_ID=scalar("AWS_ACCESS_KEY_ID"),
        AWS_SECRET_ACCESS_KEY=scalar("AWS_SECRET_ACCESS_KEY"),
    )
    alert_webhook = scalar("BACKUP_ALERT_WEBHOOK_URL")
    alert_url = urlparse(alert_webhook)
    if (alert_url.scheme != "https" or not alert_url.netloc
            or alert_url.username or alert_url.password
            or not re.fullmatch(r"https://[A-Za-z0-9._:/?=%+-]+", alert_webhook)):
        raise ValueError("BACKUP_ALERT_WEBHOOK_URL must be a safe HTTPS webhook URL")
    backup["BACKUP_ALERT_WEBHOOK_URL"] = alert_webhook
    for name, value in backup.items():
        if any(char in value for char in "'\"`$;|&<>\n\r\t "):
            raise ValueError(f"Unsafe character in shell/systemd backup setting: {name}")
    write_env(output / "backup-sys.env", backup, compose=False)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None
