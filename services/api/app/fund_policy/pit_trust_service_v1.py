from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence


REPO_ROOT = Path(__file__).resolve().parents[4]
CONTRACT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v12-external-trust-protocol-contract-2026-08-08.json"
REVIEW_PATH = REPO_ROOT / "docs/fund/stage3-pit-v12-external-trust-protocol-independent-review-2026-08-08.json"
CONTRACT_SHA256 = "b111d8a692201dbeaa10e5d51e0f49d429210760df955ae63fe4b4f6a3686622"
REVIEW_SHA256 = "a847502c7b64888f6a4d2be5e3236859410bcea38eac1bfb374d93efce9179dc"
MAX_SAFE_INTEGER = 9_007_199_254_740_991
MAX_REQUEST_BYTES = 65_536
OVERSIZE_PREFIX_BYTES = 4_096
ZERO_DIGEST = "0" * 64


class TrustServiceError(ValueError):
    pass


class RetryableExecutionError(RuntimeError):
    pass


class FinalExecutionError(RuntimeError):
    pass


class CryptoProvider(Protocol):
    def digest(self, domain: str, payload: bytes) -> str: ...
    def sign(self, key_id: str, domain: str, payload: bytes) -> str: ...
    def verify(self, key_id: str, domain: str, payload: bytes, signature: str) -> bool: ...


class DeterministicTestCrypto:
    """Test-only deterministic MAC provider; it is not production cryptography."""

    def __init__(self, keys: Mapping[str, bytes]) -> None:
        self._keys = dict(keys)

    def digest(self, domain: str, payload: bytes) -> str:
        return hashlib.sha256(domain.encode("ascii") + b"\0" + payload).hexdigest()

    def sign(self, key_id: str, domain: str, payload: bytes) -> str:
        try:
            key = self._keys[key_id]
        except KeyError as exc:
            raise TrustServiceError("unknown signing key") from exc
        return hmac.new(key, domain.encode("ascii") + b"\0" + payload, hashlib.sha256).hexdigest()

    def verify(self, key_id: str, domain: str, payload: bytes, signature: str) -> bool:
        try:
            expected = self.sign(key_id, domain, payload)
        except TrustServiceError:
            return False
        return hmac.compare_digest(expected, signature)


def _json_value(value: Any, path: str = "$") -> Any:
    if is_dataclass(value):
        value = asdict(value)
    if value is None or isinstance(value, (str, bool)):
        return value
    if type(value) is int:
        if not 0 <= value <= MAX_SAFE_INTEGER:
            raise TrustServiceError(f"unsafe integer at {path}")
        return value
    if isinstance(value, list) or isinstance(value, tuple):
        return [_json_value(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise TrustServiceError(f"non-string key at {path}")
        return {key: _json_value(item, f"{path}.{key}") for key, item in value.items()}
    raise TrustServiceError(f"unsupported canonical JSON type at {path}")


def canonical_json(value: Any) -> bytes:
    return json.dumps(
        _json_value(value), allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")


def _exact_hex(value: str, label: str) -> None:
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise TrustServiceError(f"invalid {label}")


def _unique_sorted(values: Sequence[str], label: str, maximum: int) -> tuple[str, ...]:
    result = tuple(values)
    if not result or len(result) > maximum or result != tuple(sorted(set(result))):
        raise TrustServiceError(f"{label} must be sorted, unique, nonempty, and bounded")
    return result


@dataclass(frozen=True)
class KeyPin:
    key_id: str
    key_epoch: int
    public_key_digest: str

    def validate(self) -> None:
        if not self.key_id or not 0 <= self.key_epoch <= MAX_SAFE_INTEGER:
            raise TrustServiceError("invalid key pin identity")
        _exact_hex(self.public_key_digest, "public key digest")


@dataclass(frozen=True)
class Revocation:
    key_id: str
    revoked_at: int
    reason: str

    def validate(self) -> None:
        if not self.key_id or not self.reason or not 0 <= self.revoked_at <= MAX_SAFE_INTEGER:
            raise TrustServiceError("invalid revocation")


@dataclass(frozen=True)
class Deployment:
    deployment_id: str
    minimum_epoch: int
    measurement_digest: str

    def validate(self) -> None:
        if not self.deployment_id or not 0 <= self.minimum_epoch <= MAX_SAFE_INTEGER:
            raise TrustServiceError("invalid deployment")
        _exact_hex(self.measurement_digest, "measurement digest")


@dataclass(frozen=True)
class ClientKeyRegistry:
    registry_id: str
    epoch: int
    keys: tuple[KeyPin, ...]
    revocations: tuple[Revocation, ...]
    root_key_id: str
    signature: str

    def unsigned(self) -> dict[str, Any]:
        body = asdict(self)
        body.pop("signature")
        return body

    def validate(self, crypto: CryptoProvider, trusted_root_key_id: str) -> None:
        if not self.registry_id or not 0 <= self.epoch <= MAX_SAFE_INTEGER or self.root_key_id != trusted_root_key_id:
            raise TrustServiceError("invalid client registry identity")
        if not self.keys or len(self.keys) > 256:
            raise TrustServiceError("invalid client key count")
        if tuple(pin.key_id for pin in self.keys) != tuple(sorted({pin.key_id for pin in self.keys})):
            raise TrustServiceError("client keys must be sorted and unique")
        for pin in self.keys:
            pin.validate()
        for revocation in self.revocations:
            revocation.validate()
        if tuple(item.key_id for item in self.revocations) != tuple(sorted({item.key_id for item in self.revocations})):
            raise TrustServiceError("revocations must be sorted and unique")
        if not crypto.verify(self.root_key_id, "pit/client-registry/v1", canonical_json(self.unsigned()), self.signature):
            raise TrustServiceError("invalid client registry signature")


@dataclass(frozen=True)
class ExceptionAuthorityRegistry:
    registry_id: str
    epoch: int
    issuer_keys: tuple[KeyPin, ...]
    status_keys: tuple[KeyPin, ...]
    revocations: tuple[Revocation, ...]
    root_key_id: str
    signature: str

    def unsigned(self) -> dict[str, Any]:
        body = asdict(self)
        body.pop("signature")
        return body

    def validate(self, crypto: CryptoProvider, trusted_root_key_id: str) -> None:
        if not self.registry_id or not 0 <= self.epoch <= MAX_SAFE_INTEGER or self.root_key_id != trusted_root_key_id:
            raise TrustServiceError("invalid exception registry identity")
        for name, pins in (("issuer", self.issuer_keys), ("status", self.status_keys)):
            if not pins or len(pins) > 64 or tuple(pin.key_id for pin in pins) != tuple(sorted({pin.key_id for pin in pins})):
                raise TrustServiceError(f"invalid {name} key registry")
            for pin in pins:
                pin.validate()
        for revocation in self.revocations:
            revocation.validate()
        if tuple(item.key_id for item in self.revocations) != tuple(sorted({item.key_id for item in self.revocations})):
            raise TrustServiceError("exception revocations must be sorted and unique")
        if not crypto.verify(self.root_key_id, "pit/exception-registry/v1", canonical_json(self.unsigned()), self.signature):
            raise TrustServiceError("invalid exception registry signature")


@dataclass(frozen=True)
class ServiceTrustRoot:
    trust_root_id: str
    epoch: int
    client_registry_digest: str
    exception_registry_digest: str
    approved_deployments: tuple[Deployment, ...]
    service_key: KeyPin
    audit_key: KeyPin
    offline_root_key_id: str
    signature: str

    def unsigned(self) -> dict[str, Any]:
        body = asdict(self)
        body.pop("signature")
        return body

    def validate(self, crypto: CryptoProvider, pinned_offline_root: str) -> None:
        if not self.trust_root_id or not 0 <= self.epoch <= MAX_SAFE_INTEGER or self.offline_root_key_id != pinned_offline_root:
            raise TrustServiceError("invalid service trust root identity")
        _exact_hex(self.client_registry_digest, "client registry digest")
        _exact_hex(self.exception_registry_digest, "exception registry digest")
        self.service_key.validate()
        self.audit_key.validate()
        if not self.approved_deployments or tuple(item.deployment_id for item in self.approved_deployments) != tuple(sorted({item.deployment_id for item in self.approved_deployments})):
            raise TrustServiceError("deployments must be sorted and unique")
        for deployment in self.approved_deployments:
            deployment.validate()
        if not crypto.verify(self.offline_root_key_id, "pit/service-trust-root/v1", canonical_json(self.unsigned()), self.signature):
            raise TrustServiceError("invalid service trust root signature")


@dataclass(frozen=True)
class HandshakeTranscript:
    protocol_id: str
    protocol_version: int
    deployment_id: str
    deployment_epoch: int
    client_registry_digest: str
    exception_registry_digest: str
    service_trust_root_digest: str
    channel_binding_digest: str
    client_nonce: str
    service_nonce: str
    client_key_id: str
    service_key_id: str
    issued_at: int
    expires_at: int
    client_signature: str
    service_signature: str

    def unsigned(self) -> dict[str, Any]:
        body = asdict(self)
        body.pop("client_signature")
        body.pop("service_signature")
        return body

    def validate(self, crypto: CryptoProvider, now: int) -> None:
        if self.protocol_id != "pit-trust-service" or self.protocol_version != 1:
            raise TrustServiceError("handshake downgrade")
        for value, label in (
            (self.client_registry_digest, "client registry digest"),
            (self.exception_registry_digest, "exception registry digest"),
            (self.service_trust_root_digest, "service trust root digest"),
            (self.channel_binding_digest, "channel binding digest"),
        ):
            _exact_hex(value, label)
        if not self.client_nonce or not self.service_nonce or not self.issued_at <= now <= self.expires_at:
            raise TrustServiceError("invalid or expired handshake")
        payload = canonical_json(self.unsigned())
        if not crypto.verify(self.client_key_id, "pit/handshake/client/v1", payload, self.client_signature):
            raise TrustServiceError("invalid handshake client signature")
        if not crypto.verify(self.service_key_id, "pit/handshake/service/v1", payload, self.service_signature):
            raise TrustServiceError("invalid handshake service signature")


@dataclass(frozen=True)
class HistoricalExceptionBinding:
    exception_id: str
    exception_epoch: int
    issuer_key_id: str
    status_registry_digest: str
    status: str
    expires_at: int
    issuer_signature: str
    status_key_id: str
    status_signature: str

    def unsigned_issuer(self) -> dict[str, Any]:
        body = asdict(self)
        body.pop("issuer_signature")
        body.pop("status_key_id")
        body.pop("status_signature")
        return body

    def unsigned_status(self) -> dict[str, Any]:
        return {
            "exception_id": self.exception_id,
            "exception_epoch": self.exception_epoch,
            "status": self.status,
            "expires_at": self.expires_at,
            "status_registry_digest": self.status_registry_digest,
        }

    def validate(self, crypto: CryptoProvider, now: int, registry: ExceptionAuthorityRegistry) -> None:
        if not self.exception_id or self.status != "active" or now > self.expires_at:
            raise TrustServiceError("inactive historical exception")
        _exact_hex(self.status_registry_digest, "status registry digest")
        revoked = {item.key_id for item in registry.revocations if item.revoked_at <= now}
        issuer_ids = {item.key_id for item in registry.issuer_keys}
        status_ids = {item.key_id for item in registry.status_keys}
        if self.issuer_key_id not in issuer_ids - revoked or self.status_key_id not in status_ids - revoked:
            raise TrustServiceError("untrusted historical exception key")
        if not crypto.verify(self.issuer_key_id, "pit/historical-exception/v1", canonical_json(self.unsigned_issuer()), self.issuer_signature):
            raise TrustServiceError("invalid historical exception signature")
        if not crypto.verify(self.status_key_id, "pit/exception-status/v1", canonical_json(self.unsigned_status()), self.status_signature):
            raise TrustServiceError("invalid exception status signature")


@dataclass(frozen=True)
class LogicalRequest:
    request_id: str
    owner_id: str
    requested_features: tuple[str, ...]
    purpose: str
    budget_units: int
    issued_at: int
    expires_at: int
    historical_exception: HistoricalExceptionBinding | None = None

    def validate(self, now: int) -> None:
        if not self.request_id or not self.owner_id or self.purpose != "results_blind_trust_prototype":
            raise TrustServiceError("invalid logical request identity")
        _unique_sorted(self.requested_features, "requested features", 4096)
        if not 0 <= self.budget_units <= MAX_SAFE_INTEGER or not self.issued_at <= now <= self.expires_at:
            raise TrustServiceError("expired request or invalid budget")


@dataclass(frozen=True)
class AttemptEnvelope:
    idempotency_key: str
    nonce: str
    client_key_id: str
    client_key_epoch: int
    handshake_digest: str
    logical_request: LogicalRequest
    client_signature: str

    def unsigned(self) -> dict[str, Any]:
        body = asdict(self)
        body.pop("client_signature")
        return body


@dataclass(frozen=True)
class AdmissionPolicy:
    authorized_owners: tuple[str, ...]
    authorized_features: tuple[str, ...]
    maximum_budget_units: int

    def validate(self) -> None:
        _unique_sorted(self.authorized_owners, "authorized owners", 1024)
        _unique_sorted(self.authorized_features, "authorized features", 4096)
        if not 0 <= self.maximum_budget_units <= MAX_SAFE_INTEGER:
            raise TrustServiceError("invalid maximum budget")


@dataclass(frozen=True)
class ServiceResponse:
    status: str
    artifact_type: str
    artifact: Mapping[str, Any]
    receipt: Mapping[str, Any]


class PitTrustServiceV1:
    STATES = {"PROCESSING", "COMMITTED", "FAILED_RETRYABLE", "FAILED_FINAL"}
    ARTIFACT_TYPES = {
        "processing_transition", "result_commit", "retryable_failure", "final_failure",
        "committed_retry_observation", "final_retry_observation", "in_progress_observation",
        "conflict_observation", "admission_rejection", "pre_digest_rejection",
    }

    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        crypto: CryptoProvider,
        client_registry: ClientKeyRegistry,
        exception_registry: ExceptionAuthorityRegistry,
        trust_root: ServiceTrustRoot,
        pinned_client_root_key_id: str,
        pinned_exception_root_key_id: str,
        pinned_offline_root_key_id: str,
        policy: AdmissionPolicy,
        now: Callable[[], int],
    ) -> None:
        self.db = connection
        self.db.row_factory = sqlite3.Row
        self.crypto = crypto
        self.client_registry = client_registry
        self.exception_registry = exception_registry
        self.trust_root = trust_root
        self.policy = policy
        self.now = now
        self._verify_source_bindings()
        client_registry.validate(crypto, pinned_client_root_key_id)
        exception_registry.validate(crypto, pinned_exception_root_key_id)
        trust_root.validate(crypto, pinned_offline_root_key_id)
        client_digest = crypto.digest("pit/client-registry/content/v1", canonical_json(client_registry))
        exception_digest = crypto.digest("pit/exception-registry/content/v1", canonical_json(exception_registry))
        if client_digest != trust_root.client_registry_digest or exception_digest != trust_root.exception_registry_digest:
            raise TrustServiceError("trust registry digest mismatch")
        policy.validate()
        self._create_schema()

    @staticmethod
    def _verify_source_bindings() -> None:
        for path, expected in ((CONTRACT_PATH, CONTRACT_SHA256), (REVIEW_PATH, REVIEW_SHA256)):
            if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise TrustServiceError("v12 source binding changed")

    def _create_schema(self) -> None:
        self.db.executescript(
            """
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS requests (
                idempotency_key TEXT PRIMARY KEY,
                logical_digest TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('PROCESSING','COMMITTED','FAILED_RETRYABLE','FAILED_FINAL')),
                result_digest TEXT,
                final_artifact_json BLOB,
                updated_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS nonces (
                client_key_id TEXT NOT NULL,
                nonce TEXT NOT NULL,
                first_seen_at INTEGER NOT NULL,
                PRIMARY KEY(client_key_id, nonce)
            );
            CREATE TABLE IF NOT EXISTS artifacts (
                digest TEXT PRIMARY KEY,
                artifact_type TEXT NOT NULL,
                body_json BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit_events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                idempotency_key TEXT,
                logical_digest TEXT,
                artifact_type TEXT NOT NULL,
                artifact_digest TEXT NOT NULL,
                previous_digest TEXT NOT NULL,
                event_digest TEXT NOT NULL UNIQUE,
                created_at INTEGER NOT NULL,
                signature TEXT NOT NULL
            );
            """
        )

    def _key_is_current(self, key_id: str, key_epoch: int, now: int) -> bool:
        pins = {pin.key_id: pin for pin in self.client_registry.keys}
        revoked = {item.key_id for item in self.client_registry.revocations if item.revoked_at <= now}
        return key_id in pins and key_id not in revoked and pins[key_id].key_epoch == key_epoch

    def validate_handshake(self, handshake: HandshakeTranscript) -> str:
        now = self.now()
        handshake.validate(self.crypto, now)
        client_digest = self.crypto.digest("pit/client-registry/content/v1", canonical_json(self.client_registry))
        exception_digest = self.crypto.digest("pit/exception-registry/content/v1", canonical_json(self.exception_registry))
        trust_digest = self.crypto.digest("pit/service-trust-root/content/v1", canonical_json(self.trust_root))
        deployment = {item.deployment_id: item for item in self.trust_root.approved_deployments}.get(handshake.deployment_id)
        if (
            deployment is None
            or handshake.deployment_epoch < deployment.minimum_epoch
            or handshake.client_registry_digest != client_digest
            or handshake.exception_registry_digest != exception_digest
            or handshake.service_trust_root_digest != trust_digest
            or handshake.client_key_id not in {pin.key_id for pin in self.client_registry.keys}
            or handshake.service_key_id != self.trust_root.service_key.key_id
        ):
            raise TrustServiceError("handshake trust binding mismatch")
        return self.crypto.digest("pit/handshake/content/v1", canonical_json(handshake))

    @staticmethod
    def bounded_body(raw: bytes, *, authenticated_length: int) -> tuple[bytes | None, Mapping[str, Any] | None]:
        if not 0 <= authenticated_length <= MAX_SAFE_INTEGER:
            raise TrustServiceError("invalid authenticated length")
        if authenticated_length > MAX_REQUEST_BYTES:
            prefix = raw[:OVERSIZE_PREFIX_BYTES]
            artifact = {
                "kind": "request_too_large",
                "authenticated_length": authenticated_length,
                "observed_prefix_length": len(prefix),
                "prefix_digest": hashlib.sha256(b"pit/oversize-prefix/v1\0" + prefix).hexdigest(),
                "connection_action": "close_without_reading_remainder",
            }
            return None, artifact
        if len(raw) != authenticated_length:
            artifact = {
                "kind": "framing_length_mismatch",
                "authenticated_length": authenticated_length,
                "observed_length": len(raw),
                "bounded_body_digest": hashlib.sha256(b"pit/bounded-invalid-body/v1\0" + raw).hexdigest(),
                "connection_action": "close",
            }
            return None, artifact
        return raw, None

    def record_pre_digest_rejection(self, artifact: Mapping[str, Any]) -> ServiceResponse:
        expected = {
            "request_too_large": {
                "kind", "authenticated_length", "observed_prefix_length", "prefix_digest", "connection_action"
            },
            "framing_length_mismatch": {
                "kind", "authenticated_length", "observed_length", "bounded_body_digest", "connection_action"
            },
        }
        kind = artifact.get("kind")
        if kind not in expected or set(artifact) != expected[kind]:
            raise TrustServiceError("invalid pre-digest rejection artifact")
        if kind == "request_too_large":
            if artifact["connection_action"] != "close_without_reading_remainder":
                raise TrustServiceError("invalid oversize connection action")
            _exact_hex(artifact["prefix_digest"], "prefix digest")
        else:
            if artifact["connection_action"] != "close":
                raise TrustServiceError("invalid framing connection action")
            _exact_hex(artifact["bounded_body_digest"], "bounded body digest")
        canonical_json(artifact)
        with self.db:
            return self._record_artifact_and_audit(
                "pre_digest_rejection", artifact, None, None, self.now()
            )

    def handle(
        self,
        envelope: AttemptEnvelope,
        handshake: HandshakeTranscript,
        executor: Callable[[LogicalRequest], Mapping[str, Any]],
    ) -> ServiceResponse:
        now = self.now()
        handshake_digest = self.validate_handshake(handshake)
        envelope.logical_request.validate(now)
        if not envelope.idempotency_key or not envelope.nonce or envelope.handshake_digest != handshake_digest:
            raise TrustServiceError("invalid attempt envelope")
        logical_digest = self.crypto.digest("pit/logical-request/v1", canonical_json(envelope.logical_request))
        if not self.crypto.verify(
            envelope.client_key_id,
            "pit/attempt-envelope/v1",
            canonical_json(envelope.unsigned()),
            envelope.client_signature,
        ):
            raise TrustServiceError("invalid attempt signature")

        self.db.execute("BEGIN IMMEDIATE")
        try:
            predicates = self._admission_predicates(envelope, now)
            row = self.db.execute(
                "SELECT * FROM requests WHERE idempotency_key = ?", (envelope.idempotency_key,)
            ).fetchone()
            response = self._dispatch(row, envelope, logical_digest, predicates, executor, now)
            self.db.commit()
            return response
        except Exception:
            self.db.rollback()
            raise

    def _admission_predicates(self, envelope: AttemptEnvelope, now: int) -> dict[str, bool]:
        request = envelope.logical_request
        current_key = self._key_is_current(envelope.client_key_id, envelope.client_key_epoch, now)
        authorized = (
            current_key
            and request.owner_id in self.policy.authorized_owners
            and set(request.requested_features) <= set(self.policy.authorized_features)
        )
        within_budget = request.budget_units <= self.policy.maximum_budget_units
        exception_valid = True
        if request.historical_exception is not None:
            try:
                request.historical_exception.validate(self.crypto, now, self.exception_registry)
            except TrustServiceError:
                exception_valid = False
        nonce_fresh = self.db.execute(
            "SELECT 1 FROM nonces WHERE client_key_id = ? AND nonce = ?",
            (envelope.client_key_id, envelope.nonce),
        ).fetchone() is None
        return {
            "authorized": authorized,
            "within_budget": within_budget,
            "exception_valid": exception_valid,
            "nonce_fresh": nonce_fresh,
        }

    def _dispatch(
        self,
        row: sqlite3.Row | None,
        envelope: AttemptEnvelope,
        logical_digest: str,
        predicates: Mapping[str, bool],
        executor: Callable[[LogicalRequest], Mapping[str, Any]],
        now: int,
    ) -> ServiceResponse:
        key = envelope.idempotency_key
        failure = next(
            (name for name in ("nonce_fresh", "authorized", "within_budget", "exception_valid") if not predicates[name]),
            None,
        )
        if row is not None and failure is not None:
            artifact = {
                "kind": "admission_rejected",
                "reason": failure,
                "nonce_consumed": predicates["nonce_fresh"],
                "main_state_unchanged": True,
            }
            if predicates["nonce_fresh"]:
                self._consume_nonce(envelope, now)
            return self._record_artifact_and_audit(
                "admission_rejection", artifact, key, logical_digest, now
            )
        if row is not None:
            self._consume_nonce(envelope, now)
        if row is not None and row["logical_digest"] != logical_digest:
            return self._record_artifact_and_audit(
                "conflict_observation",
                {"kind": "idempotency_conflict", "stored_logical_digest": row["logical_digest"], "incoming_logical_digest": logical_digest},
                key, logical_digest, now,
            )
        if row is not None and row["state"] == "COMMITTED":
            return self._record_artifact_and_audit(
                "committed_retry_observation",
                {"kind": "committed_retry", "result_digest": row["result_digest"], "attempt_nonce": envelope.nonce},
                key, logical_digest, now,
            )
        if row is not None and row["state"] == "FAILED_FINAL":
            return self._record_artifact_and_audit(
                "final_retry_observation",
                {"kind": "final_retry", "stored_artifact": json.loads(row["final_artifact_json"])},
                key, logical_digest, now,
            )
        if row is not None and row["state"] == "PROCESSING":
            return self._record_artifact_and_audit(
                "in_progress_observation",
                {"kind": "in_progress", "updated_at": row["updated_at"]}, key, logical_digest, now,
            )

        if failure is not None:
            artifact = {"kind": "admission_rejected", "reason": failure, "nonce_consumed": predicates["nonce_fresh"]}
            if predicates["nonce_fresh"]:
                self._consume_nonce(envelope, now)
            self.db.execute(
                "INSERT OR REPLACE INTO requests VALUES (?, ?, 'FAILED_FINAL', NULL, ?, ?)",
                (key, logical_digest, canonical_json(artifact), now),
            )
            return self._record_artifact_and_audit("admission_rejection", artifact, key, logical_digest, now)

        if row is None:
            self._consume_nonce(envelope, now)
        self.db.execute(
            "INSERT OR REPLACE INTO requests VALUES (?, ?, 'PROCESSING', NULL, NULL, ?)",
            (key, logical_digest, now),
        )
        self._record_artifact_and_audit(
            "processing_transition", {"kind": "processing_created_or_takeover", "prior_state": row["state"] if row else "ABSENT"}, key, logical_digest, now
        )
        try:
            result_content = _json_value(executor(envelope.logical_request), "$.result")
            result = {
                "kind": "results_blind_reference_result",
                "logical_request_digest": logical_digest,
                "content": result_content,
                "historical_exception_digest": self.crypto.digest(
                    "pit/historical-exception-binding/v1", canonical_json(envelope.logical_request.historical_exception)
                ) if envelope.logical_request.historical_exception else ZERO_DIGEST,
                "created_at": now,
            }
            result_digest = self.crypto.digest("pit/result/v1", canonical_json(result))
            self.db.execute(
                "UPDATE requests SET state='COMMITTED', result_digest=?, final_artifact_json=?, updated_at=? WHERE idempotency_key=?",
                (result_digest, canonical_json(result), now, key),
            )
            return self._record_artifact_and_audit("result_commit", result, key, logical_digest, now)
        except RetryableExecutionError as exc:
            artifact = {"kind": "retryable_failure", "reason": str(exc) or "retryable_execution_failure"}
            self.db.execute(
                "UPDATE requests SET state='FAILED_RETRYABLE', final_artifact_json=?, updated_at=? WHERE idempotency_key=?",
                (canonical_json(artifact), now, key),
            )
            return self._record_artifact_and_audit("retryable_failure", artifact, key, logical_digest, now)
        except FinalExecutionError as exc:
            artifact = {"kind": "final_failure", "reason": str(exc) or "final_execution_failure"}
            self.db.execute(
                "UPDATE requests SET state='FAILED_FINAL', final_artifact_json=?, updated_at=? WHERE idempotency_key=?",
                (canonical_json(artifact), now, key),
            )
            return self._record_artifact_and_audit("final_failure", artifact, key, logical_digest, now)
        except Exception as exc:
            artifact = {
                "kind": "retryable_failure",
                "reason": f"contained_internal_failure:{type(exc).__name__}",
            }
            self.db.execute(
                "UPDATE requests SET state='FAILED_RETRYABLE', final_artifact_json=?, updated_at=? WHERE idempotency_key=?",
                (canonical_json(artifact), now, key),
            )
            return self._record_artifact_and_audit("retryable_failure", artifact, key, logical_digest, now)

    def _consume_nonce(self, envelope: AttemptEnvelope, now: int) -> None:
        self.db.execute(
            "INSERT INTO nonces(client_key_id, nonce, first_seen_at) VALUES (?, ?, ?)",
            (envelope.client_key_id, envelope.nonce, now),
        )

    def _record_artifact_and_audit(
        self,
        artifact_type: str,
        artifact: Mapping[str, Any],
        idempotency_key: str | None,
        logical_digest: str | None,
        now: int,
    ) -> ServiceResponse:
        if artifact_type not in self.ARTIFACT_TYPES:
            raise TrustServiceError("unknown artifact type")
        artifact_bytes = canonical_json(artifact)
        artifact_digest = self.crypto.digest(f"pit/artifact/{artifact_type}/v1", artifact_bytes)
        self.db.execute(
            "INSERT OR IGNORE INTO artifacts(digest, artifact_type, body_json) VALUES (?, ?, ?)",
            (artifact_digest, artifact_type, artifact_bytes),
        )
        previous = self.db.execute(
            "SELECT event_digest FROM audit_events ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        previous_digest = previous[0] if previous else ZERO_DIGEST
        event = {
            "event_type": artifact_type,
            "idempotency_key": idempotency_key,
            "logical_digest": logical_digest,
            "artifact_type": artifact_type,
            "artifact_digest": artifact_digest,
            "previous_digest": previous_digest,
            "created_at": now,
        }
        event_digest = self.crypto.digest("pit/audit-event/v1", canonical_json(event))
        signature = self.crypto.sign(self.trust_root.audit_key.key_id, "pit/audit-signature/v1", event_digest.encode("ascii"))
        cursor = self.db.execute(
            """INSERT INTO audit_events(
                   event_type,idempotency_key,logical_digest,artifact_type,artifact_digest,
                   previous_digest,event_digest,created_at,signature
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (artifact_type, idempotency_key, logical_digest, artifact_type, artifact_digest, previous_digest, event_digest, now, signature),
        )
        receipt_unsigned = {
            "audit_sequence": cursor.lastrowid,
            "event_digest": event_digest,
            "artifact_digest": artifact_digest,
            "artifact_type": artifact_type,
            "previous_digest": previous_digest,
            "committed_at": now,
        }
        receipt = {
            **receipt_unsigned,
            "audit_key_id": self.trust_root.audit_key.key_id,
            "signature": self.crypto.sign(
                self.trust_root.audit_key.key_id, "pit/audit-receipt/v1", canonical_json(receipt_unsigned)
            ),
        }
        return ServiceResponse(artifact.get("kind", artifact_type), artifact_type, artifact, receipt)

    def verify_audit_chain(self) -> bool:
        previous = ZERO_DIGEST
        for row in self.db.execute("SELECT * FROM audit_events ORDER BY sequence"):
            event = {
                "event_type": row["event_type"],
                "idempotency_key": row["idempotency_key"],
                "logical_digest": row["logical_digest"],
                "artifact_type": row["artifact_type"],
                "artifact_digest": row["artifact_digest"],
                "previous_digest": row["previous_digest"],
                "created_at": row["created_at"],
            }
            digest = self.crypto.digest("pit/audit-event/v1", canonical_json(event))
            if row["previous_digest"] != previous or row["event_digest"] != digest:
                return False
            if not self.crypto.verify(
                self.trust_root.audit_key.key_id, "pit/audit-signature/v1", digest.encode("ascii"), row["signature"]
            ):
                return False
            previous = digest
        return True


def prototype_authority() -> dict[str, bool]:
    return {
        "network_deployment_authorized": False,
        "feature_value_access_authorized": False,
        "outcome_value_access_authorized": False,
        "model_authorized": False,
        "allocation_authorized": False,
        "orders_authorized": False,
        "trades_authorized": False,
    }
