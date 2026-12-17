"""Secret lookup: environment variables first, then Azure Key Vault (optional).

Secrets are never logged. Key Vault is used only when AZURE_KEY_VAULT_URL is set,
authenticating with DefaultAzureCredential (a Microsoft Entra ID service principal
via AZURE_CLIENT_ID / AZURE_TENANT_ID / AZURE_CLIENT_SECRET, or a developer login).
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def _load_env_file() -> None:
    """Read KEY=VALUE lines from .env without overriding variables already set."""
    if not _ENV_FILE.exists():
        return
    for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


_load_env_file()


class SecretNotFoundError(RuntimeError):
    pass


def get_secret(name: str) -> str:
    """Return a secret by name. Env var NAME wins; otherwise Key Vault secret name-with-dashes."""
    value = os.getenv(name)
    if value:
        return value

    vault_url = os.getenv("AZURE_KEY_VAULT_URL")
    if vault_url:
        try:
            from azure.identity import DefaultAzureCredential
            from azure.keyvault.secrets import SecretClient
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise SecretNotFoundError(
                "AZURE_KEY_VAULT_URL is set but azure-identity / azure-keyvault-secrets are not installed"
            ) from exc
        client = SecretClient(vault_url=vault_url, credential=DefaultAzureCredential())
        kv_name = name.lower().replace("_", "-")
        log.info("Reading secret '%s' from Azure Key Vault", kv_name)
        return client.get_secret(kv_name).value

    raise SecretNotFoundError(f"Secret {name} not found in environment or Key Vault")
