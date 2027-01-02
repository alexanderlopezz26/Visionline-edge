"""Opt-in Cloudflare Tunnel and 256-bit cryptographic remote access credential manager."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .cluster import read_protected_file, write_protected_file
from .runtime_paths import APP_ROOT, get_data_dir

_HOST_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))+$"
)


def validate_remote_hostname(hostname: str) -> str:
    cleaned = (hostname or "").strip().lower()
    if not cleaned or not _HOST_RE.match(cleaned):
        raise ValueError("Remote hostname must be a valid public domain name.")
    return cleaned


def default_tunnel_config_path(data_dir: Path | None = None) -> Path:
    root = data_dir if data_dir is not None else get_data_dir()
    return root / "config" / "cloudflare-tunnel.dpapi"


def default_remote_credential_path(data_dir: Path | None = None) -> Path:
    root = data_dir if data_dir is not None else get_data_dir()
    return root / "config" / "remote-access-token.dpapi"


def load_tunnel_config(path: Path | None = None, *, include_token: bool = False) -> dict:
    """Load saved Cloudflare Tunnel config. Named-tunnel token is stripped unless requested."""
    target = path if path is not None else default_tunnel_config_path()
    default = {
        "enabled": False,
        "mode": "quick",
        "hostname": "",
        "require_cf_access": False,
        "cf_access_team_domain": "",
        "cf_access_aud": "",
        "has_token": False,
    }
    raw = read_protected_file(target)
    if not raw:
        return {**default, "token": ""} if include_token else default
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        return {**default, "token": ""} if include_token else default
    token = str(data.get("token") or "")
    result = {
        "enabled": bool(data.get("enabled", False)),
        "mode": data.get("mode") if data.get("mode") in {"named", "quick"} else "quick",
        "hostname": str(data.get("hostname") or "").strip(),
        "require_cf_access": bool(data.get("require_cf_access", False)),
        "cf_access_team_domain": str(data.get("cf_access_team_domain") or "").strip(),
        "cf_access_aud": str(data.get("cf_access_aud") or "").strip(),
        "has_token": bool(token),
    }
    if include_token:
        result["token"] = token
    return result


def save_tunnel_config(config: dict, path: Path | None = None) -> dict:
    """Validate and store Cloudflare Tunnel settings encrypted with Windows DPAPI."""
    target = path if path is not None else default_tunnel_config_path()
    mode = str(config.get("mode") or "quick").strip().lower()
    if mode not in {"named", "quick"}:
        raise ValueError("Tunnel mode must be 'named' or 'quick'.")

    hostname = str(config.get("hostname") or "").strip()
    if mode == "named" and hostname:
        hostname = validate_remote_hostname(hostname)

    team_domain = str(config.get("cf_access_team_domain") or "").strip()
    if team_domain and not team_domain.startswith("https://"):
        raise ValueError("Cloudflare Access team domain must start with https://.")

    previous = load_tunnel_config(target, include_token=True)
    token = str(config.get("token") or "").strip()
    if not token and previous.get("token") and not config.get("clear_token"):
        token = previous["token"]

    stored = {
        "version": 1,
        "enabled": bool(config.get("enabled", False)),
        "mode": mode,
        "hostname": hostname,
        "require_cf_access": bool(config.get("require_cf_access", False)),
        "cf_access_team_domain": team_domain,
        "cf_access_aud": str(config.get("cf_access_aud") or "").strip(),
        "token": token,
    }
    payload = json.dumps(stored, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    write_protected_file(payload, target, "VisionLine Cloudflare Tunnel")
    return {k: v for k, v in stored.items() if k not in {"token", "version"}} | {"has_token": bool(token)}


def clear_tunnel_config(path: Path | None = None) -> None:
    target = path if path is not None else default_tunnel_config_path()
    target.unlink(missing_ok=True)


def generate_remote_credential() -> str:
    """Generate a 256-bit cryptographically secure VisionLine remote access credential."""
    return secrets.token_urlsafe(32)


def _hash_credential(credential: str, salt: bytes) -> str:
    digest = hashlib.pbkdf2_hmac("sha256", credential.encode("utf-8"), salt, 200_000)
    return digest.hex()


def create_or_rotate_remote_credential(data_dir: Path | None = None) -> dict:
    """Create or rotate the VisionLine remote access credential (256-bit entropy).

    Returns metadata plus the plaintext credential once so the launcher can present it
    securely to the operator. The credential is stored DPAPI-encrypted and never logged.
    """
    target = default_remote_credential_path(data_dir)
    credential = generate_remote_credential()
    salt = secrets.token_bytes(16)
    created_at = datetime.now(timezone.utc).isoformat()
    record = {
        "version": 1,
        "salt_hex": salt.hex(),
        "hash_hex": _hash_credential(credential, salt),
        "created_at": created_at,
        "entropy_bits": 256,
    }
    payload = json.dumps(record, separators=(",", ":")).encode("utf-8")
    write_protected_file(payload, target, "VisionLine Remote Access Credential")
    return {
        "credential": credential,
        "created_at": created_at,
        "entropy_bits": 256,
        "hash_hex": record["hash_hex"],
        "salt_hex": record["salt_hex"],
    }


def load_remote_credential_record(data_dir: Path | None = None) -> dict | None:
    """Load the stored PBKDF2 hash record (never containing the plaintext credential)."""
    target = default_remote_credential_path(data_dir)
    raw = read_protected_file(target)
    if not raw:
        return None
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or not data.get("hash_hex") or not data.get("salt_hex"):
        return None
    return data


def verify_remote_credential(candidate: str, record: dict | None) -> bool:
    """Verify a candidate remote access credential in constant time."""
    if not candidate or not record:
        return False
    try:
        salt = bytes.fromhex(str(record["salt_hex"]))
        expected = str(record["hash_hex"])
    except (KeyError, ValueError):
        return False
    actual = _hash_credential(candidate.strip(), salt)
    return hmac.compare_digest(actual, expected)


def revoke_remote_credential(data_dir: Path | None = None) -> bool:
    """Revoke and delete the stored remote access credential."""
    target = default_remote_credential_path(data_dir)
    existed = target.is_file()
    target.unlink(missing_ok=True)
    return existed


def discover_cloudflared(app_root: Path | None = None, data_dir: Path | None = None) -> str:
    root = app_root if app_root is not None else APP_ROOT
    data = data_dir if data_dir is not None else get_data_dir()
    local_app = Path(os.environ.get("LOCALAPPDATA") or data.parent)
    candidates = [
        root.parent / "tools" / "cloudflared.exe",
        root / "tools" / "cloudflared.exe",
        data / "tools" / "cloudflared.exe",
        local_app / "VisionLineEdgeQA" / "tools" / "cloudflared.exe",
        local_app / "AutoPack" / "tools" / "cloudflared.exe",
        Path(r"C:\Program Files (x86)\cloudflared\cloudflared.exe"),
        Path(r"C:\Program Files\cloudflared\cloudflared.exe"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return shutil.which("cloudflared") or ""


def verify_cloudflared_signature(exe_path: Path) -> bool:
    """Verify Windows Authenticode signature before executing cloudflared.exe."""
    if os.name != "nt":
        return exe_path.is_file()
    if not exe_path.is_file():
        return False
    try:
        escaped = str(exe_path).replace("'", "''")
        shell_exe = shutil.which("pwsh") or "powershell.exe"
        env = os.environ.copy()
        if Path(shell_exe).name.lower() == "powershell.exe":
            env.pop("PSModulePath", None)
        proc = subprocess.run(
            [
                shell_exe, "-NoProfile", "-NonInteractive", "-Command",
                f"$s = Get-AuthenticodeSignature -LiteralPath '{escaped}'; "
                "if ($s.Status -eq 'Valid' -and $s.SignerCertificate.Subject -match 'Cloudflare') { exit 0 } else { exit 1 }",
            ],
            capture_output=True, text=True, timeout=25, check=False, env=env,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def build_tunnel_launch(cloudflared_exe: str, local_port: int, config: dict) -> tuple[list[str], dict[str, str]]:
    """Build cloudflared arguments and env without ever passing tokens on the command line."""
    if not 1 <= int(local_port) <= 65535:
        raise ValueError("Invalid local HTTP port.")
    mode = config.get("mode", "quick")
    env: dict[str, str] = {}
    if mode == "named":
        token = str(config.get("token") or "").strip()
        if not token:
            raise ValueError("A Cloudflare Tunnel token is required for named tunnel mode.")
        env["TUNNEL_TOKEN"] = token
        args = [cloudflared_exe, "tunnel", "--no-autoupdate", "--protocol", "http2", "run"]
        return args, env

    args = [
        cloudflared_exe, "tunnel", "--no-autoupdate", "--protocol", "http2",
        "--url", f"http://127.0.0.1:{int(local_port)}",
    ]
    return args, env
