from __future__ import annotations

import gzip
import logging
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

log = logging.getLogger(__name__)

_S3_CLIENT = None


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "1" if default else "0")
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def object_store_enabled() -> bool:
    return _env_bool("DOCLOADER_OBJECT_STORE_ENABLED", False)


def object_store_backend() -> str:
    return (os.getenv("DOCLOADER_OBJECT_STORE_BACKEND", "s3") or "s3").strip().lower()


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return int(default)
    try:
        return int(str(raw).strip())
    except Exception:
        return int(default)


def _normalize_key(key: str) -> str:
    return "/".join([p for p in str(key or "").replace("\\", "/").split("/") if p and p != "."])


def _metadata_str_map(metadata: dict[str, Any] | None) -> dict[str, str]:
    if not metadata:
        return {}
    out: dict[str, str] = {}
    for k, v in metadata.items():
        kk = str(k).strip()
        if not kk:
            continue
        vv = "" if v is None else str(v)
        if len(vv) > 1000:
            vv = vv[:1000]
        out[kk] = vv
    return out


def _s3_client():
    global _S3_CLIENT
    if _S3_CLIENT is not None:
        return _S3_CLIENT
    try:
        import boto3  # type: ignore
        from botocore.config import Config  # type: ignore
    except Exception as e:  # noqa: BLE001
        raise RuntimeError("boto3 not installed; cannot use s3 object store backend") from e

    connect_timeout = max(1, _env_int("DOCLOADER_S3_CONNECT_TIMEOUT_SECONDS", 5))
    read_timeout = max(1, _env_int("DOCLOADER_S3_READ_TIMEOUT_SECONDS", 15))
    max_attempts = max(1, _env_int("DOCLOADER_S3_MAX_ATTEMPTS", 2))
    addressing_style = (os.getenv("DOCLOADER_S3_ADDRESSING_STYLE", "auto") or "auto").strip().lower()
    verify_ssl = _env_bool("DOCLOADER_S3_VERIFY_SSL", True)

    session = boto3.session.Session(
        aws_access_key_id=os.getenv("DOCLOADER_S3_ACCESS_KEY_ID") or None,
        aws_secret_access_key=os.getenv("DOCLOADER_S3_SECRET_ACCESS_KEY") or None,
    )
    cfg = Config(
        connect_timeout=connect_timeout,
        read_timeout=read_timeout,
        retries={"max_attempts": max_attempts, "mode": "standard"},
        tcp_keepalive=True,
        s3={"addressing_style": addressing_style},
    )
    _S3_CLIENT = session.client(
        "s3",
        endpoint_url=os.getenv("DOCLOADER_S3_ENDPOINT_URL") or None,
        region_name=os.getenv("DOCLOADER_S3_REGION") or None,
        verify=verify_ssl,
        config=cfg,
    )
    log.info(
        "Object store s3 client ready region=%s endpoint=%s connect_timeout=%ss read_timeout=%ss max_attempts=%s",
        os.getenv("DOCLOADER_S3_REGION") or "",
        os.getenv("DOCLOADER_S3_ENDPOINT_URL") or "",
        connect_timeout,
        read_timeout,
        max_attempts,
    )
    return _S3_CLIENT


def put_bytes(
    *,
    key: str,
    data: bytes,
    content_type: str = "application/octet-stream",
    content_encoding: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    backend = object_store_backend()
    norm_key = _normalize_key(key)
    if not norm_key:
        raise RuntimeError("Object store key is empty")

    if backend == "fs":
        root = Path(os.getenv("DOCLOADER_OBJECT_STORE_FS_ROOT", "/tmp/docloader-object-store")).expanduser()
        path = (root / norm_key).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return {
            "backend": "fs",
            "key": norm_key,
            "path": str(path),
            "uri": f"file://{path}",
            "size_bytes": int(len(data)),
            "content_type": content_type,
            "content_encoding": content_encoding,
        }

    if backend == "s3":
        bucket = (os.getenv("DOCLOADER_S3_BUCKET") or "").strip()
        if not bucket:
            raise RuntimeError("DOCLOADER_S3_BUCKET is required for s3 backend")
        extra: dict[str, Any] = {"Bucket": bucket, "Key": norm_key, "Body": data, "ContentType": content_type}
        if content_encoding:
            extra["ContentEncoding"] = content_encoding
        md = _metadata_str_map(metadata)
        if md:
            extra["Metadata"] = md
        _s3_client().put_object(**extra)
        return {
            "backend": "s3",
            "bucket": bucket,
            "key": norm_key,
            "uri": f"s3://{bucket}/{norm_key}",
            "size_bytes": int(len(data)),
            "content_type": content_type,
            "content_encoding": content_encoding,
        }

    raise RuntimeError(f"Unsupported object store backend: {backend}")


def put_gzip_text(
    *,
    key: str,
    text: str,
    content_type: str = "text/plain; charset=utf-8",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    raw = (text or "").encode("utf-8", "ignore")
    gz = gzip.compress(raw, compresslevel=6, mtime=0)
    out = put_bytes(
        key=key,
        data=gz,
        content_type=content_type,
        content_encoding="gzip",
        metadata=metadata,
    )
    out["raw_size_bytes"] = int(len(raw))
    return out


def _parse_s3_uri(uri: str) -> tuple[str, str]:
    p = urlparse(uri)
    if p.scheme != "s3":
        raise RuntimeError(f"Unsupported URI scheme for s3 parse: {p.scheme}")
    bucket = (p.netloc or "").strip()
    key = (p.path or "").lstrip("/")
    if not bucket or not key:
        raise RuntimeError(f"Invalid s3 URI: {uri}")
    return bucket, key


def get_bytes(
    *,
    key: str | None = None,
    uri: str | None = None,
    bucket: str | None = None,
) -> bytes:
    backend = object_store_backend()
    norm_key = _normalize_key(key or "")

    if uri and backend == "s3" and uri.startswith("s3://"):
        parsed_bucket, parsed_key = _parse_s3_uri(uri)
        bucket = parsed_bucket
        norm_key = parsed_key
    elif uri and backend == "fs" and uri.startswith("file://"):
        path = Path(uri[len("file://") :])
        return path.read_bytes()

    if not norm_key:
        raise RuntimeError("Object store key is empty for read")

    if backend == "fs":
        root = Path(os.getenv("DOCLOADER_OBJECT_STORE_FS_ROOT", "/tmp/docloader-object-store")).expanduser()
        path = (root / norm_key).resolve()
        return path.read_bytes()

    if backend == "s3":
        use_bucket = (bucket or os.getenv("DOCLOADER_S3_BUCKET") or "").strip()
        if not use_bucket:
            raise RuntimeError("DOCLOADER_S3_BUCKET is required for s3 backend")
        resp = _s3_client().get_object(Bucket=use_bucket, Key=norm_key)
        body = resp.get("Body")
        if body is None:
            raise RuntimeError(f"S3 object body missing bucket={use_bucket} key={norm_key}")
        return body.read()

    raise RuntimeError(f"Unsupported object store backend: {backend}")


def get_gzip_text(
    *,
    key: str | None = None,
    uri: str | None = None,
    bucket: str | None = None,
) -> str:
    raw = get_bytes(key=key, uri=uri, bucket=bucket)
    try:
        payload = gzip.decompress(raw)
    except Exception:
        payload = raw
    return payload.decode("utf-8", "ignore")
