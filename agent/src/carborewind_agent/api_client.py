"""HTTPS client of the CarboRewind API, authenticated by the agent's client certificate."""

from __future__ import annotations

import base64
import os
import ssl
import time
from pathlib import Path
from typing import Any

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from . import package_version
from .config import AgentSettings

# Seconds to wait between attempts while the server is unreachable (about 2.5 minutes in
# all: the time an update takes to restart the server's containers).
RETRY_DELAYS = (3, 6, 12, 24, 45, 60)


class ApiError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status


def tls_context(server_ca: Path | None, client: tuple[Path, Path] | None = None) -> ssl.SSLContext:
    """TLS context verifying the API, with the agent's client certificate when given.

    Trusts the system CAs *and* ``server_ca`` (the local CA given at enrolment): the server
    can switch from its local CA to Let's Encrypt (install-server.sh --cloudflare) without
    reconfiguring the agents. Built explicitly: httpx ignores ``cert=`` combined with a
    CA-file ``verify`` in recent versions, which silently dropped the client certificate."""
    context = ssl.create_default_context()
    if server_ca is not None:
        context.load_verify_locations(cafile=str(server_ca))
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if client is not None:
        context.load_cert_chain(certfile=str(client[0]), keyfile=str(client[1]))
    return context


def _write_private(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def enroll(
    settings: AgentSettings,
    token: str,
    server_ca: Path | None = None,
    http: httpx.Client | None = None,
) -> str:
    """Create the agent key pair (kept local), send a CSR, store the issued certificate.

    ``server_ca`` verifies the API's TLS certificate during enrolment (system CAs otherwise).
    Returns the agent id.
    """
    key = ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "carborewind-agent")]))
        .sign(key, hashes.SHA256())
    )
    client = http or httpx.Client(
        base_url=str(settings.api_url), verify=tls_context(server_ca), timeout=30
    )
    try:
        response = client.post(
            "/api/agent/enroll",
            json={
                "token": token,
                "csr_pem": csr.public_bytes(serialization.Encoding.PEM).decode(),
                "version": package_version(),
            },
        )
    finally:
        if http is None:
            client.close()
    if response.status_code != 200:
        raise ApiError(response.status_code, response.text[:200])
    body = response.json()
    _write_private(
        settings.tls_key,
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )
    _write_private(settings.tls_cert, body["certificate_pem"].encode())
    _write_private(settings.tls_ca, body["ca_pem"].encode())
    return str(body["agent_id"])


class AgentApi:
    """Job protocol calls. ``http`` is injected by tests (no client certificate then)."""

    def __init__(
        self,
        settings: AgentSettings,
        http: httpx.Client | None = None,
        server_ca: Path | None = None,
    ) -> None:
        self._http = http or httpx.Client(
            base_url=str(settings.api_url),
            timeout=60,
            verify=tls_context(server_ca, (settings.tls_cert, settings.tls_key)),
        )

    def _post(self, path: str, body: Any = None, retry: bool = True) -> httpx.Response:
        """POST to the agent API. While the server is being updated (containers restarted),
        it is unreachable or answers 502/503/504 for a minute or two: wait and try again
        rather than lose a finished job's result."""
        delays = list(RETRY_DELAYS) if retry else []
        while True:
            try:
                response = self._http.post(f"/api/agent{path}", json=body)
            except httpx.TransportError as exc:
                if not delays:
                    raise ApiError(0, f"server unreachable: {exc}") from exc
                time.sleep(delays.pop(0))
                continue
            if response.status_code in (502, 503, 504) and delays:
                time.sleep(delays.pop(0))
                continue
            if response.status_code >= 400:
                raise ApiError(response.status_code, response.text[:200])
            return response

    def inventory(
        self,
        accounts: list[dict[str, Any]],
        complete: bool,
        storage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"accounts": accounts, "complete": complete}
        if storage is not None:
            body["storage"] = storage
        result: dict[str, Any] = self._post("/inventory", body).json()
        return result

    def claim(self) -> dict[str, Any] | None:
        response = self._post("/jobs/claim")
        if response.status_code == 204:
            return None
        job: dict[str, Any] = response.json()
        return job

    def heartbeat(
        self,
        job_id: str,
        checkpoint: dict[str, Any] | None,
        progress: dict[str, Any] | None = None,
        retry: bool = True,
    ) -> None:
        self._post(
            f"/jobs/{job_id}/heartbeat",
            {"checkpoint": checkpoint, "progress": progress},
            retry=retry,
        )

    def complete(self, job_id: str, payload: dict[str, Any]) -> None:
        self._post(f"/jobs/{job_id}/complete", payload)

    def purge_complete(self, job_id: str, payload: dict[str, Any]) -> None:
        self._post(f"/jobs/{job_id}/purge-complete", payload)

    def restore_complete(self, job_id: str, payload: dict[str, Any]) -> None:
        self._post(f"/jobs/{job_id}/restore-complete", payload)

    def storage_config(self) -> dict[str, Any] | None:
        """Storage settings chosen in the interface (with the share passwords)."""
        response = self._http.get("/api/agent/storage")
        if response.status_code == 204:
            return None
        if response.status_code >= 400:
            raise ApiError(response.status_code, response.text[:200])
        result: dict[str, Any] = response.json()
        return result

    def agent_config(self) -> dict[str, Any] | None:
        """Tuning chosen in Settings → Agent; None until saved once."""
        response = self._http.get("/api/agent/config")
        if response.status_code == 204:
            return None
        if response.status_code >= 400:
            raise ApiError(response.status_code, response.text[:200])
        result: dict[str, Any] = response.json()
        return result

    def storage_status(self, storage: dict[str, Any]) -> None:
        self._post("/storage-status", storage)

    def mail_stats(
        self,
        hours: list[dict[str, Any]],
        log_path: str | None,
        security: list[dict[str, Any]] | None = None,
        mailbox_log: dict[str, Any] | None = None,
        login_filter: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Hourly mail counters (absolute values), and failed logins / blocked IPs per hour;
        the answer lists account actions."""
        body: dict[str, Any] = {"hours": hours, "log": log_path}
        if security:
            body["security"] = security
        if mailbox_log is not None:
            body["mailbox_log"] = mailbox_log
        if login_filter is not None:
            body["login_filter"] = login_filter
        result: dict[str, Any] = self._post("/mail-stats", body).json()
        return result

    def ip_action_done(self, action_id: str, error: str | None) -> None:
        self._post(f"/ip-actions/{action_id}/done", {"error": error})

    def mail_action_done(self, action_id: str, error: str | None, note: str | None = None) -> None:
        body: dict[str, Any] = {"error": error}
        if note:  # what was done (signatures); only servers that send signatures read it
            body["note"] = note[:500]
        self._post(f"/account-actions/{action_id}/done", body)

    def verify_complete(self, job_id: str, payload: dict[str, Any]) -> None:
        self._post(f"/jobs/{job_id}/verify-complete", payload)

    def replicate_complete(self, job_id: str, payload: dict[str, Any]) -> None:
        self._post(f"/jobs/{job_id}/replicate-complete", payload)

    def blocklist_done(self, revision: int, domains: list[str], error: str | None) -> None:
        self._post("/blocklist-done", {"revision": revision, "domains": domains, "error": error})

    def trustlist_done(self, revision: int, domains: list[str], error: str | None) -> None:
        self._post("/trustlist-done", {"revision": revision, "domains": domains, "error": error})

    def standby_complete(self, job_id: str, payload: dict[str, Any]) -> None:
        self._post(f"/jobs/{job_id}/standby-complete", payload)

    def migrate_complete(self, job_id: str, payload: dict[str, Any]) -> None:
        self._post(f"/jobs/{job_id}/migrate-complete", payload)

    def services(self, report: dict[str, Any]) -> dict[str, Any]:
        """State of the Carbonio services and of the mail queue; the answer lists the
        queue actions to apply (empty with an older server)."""
        response = self._post("/services", report)
        if response.status_code == 204 or not response.content:
            return {}
        result: dict[str, Any] = response.json()
        return result

    def queue_action_done(self, action_id: str, error: str | None) -> None:
        self._post(f"/queue-actions/{action_id}/done", {"error": error})

    def archive_stored(self, job_id: str, entries: list[dict[str, Any]]) -> None:
        """Index of archived messages, sent before any of them is deleted."""
        self._post(f"/jobs/{job_id}/archive-stored", {"entries": entries})

    def archive_complete(self, job_id: str, payload: dict[str, Any]) -> None:
        self._post(f"/jobs/{job_id}/archive-complete", payload)

    def fetch_complete(self, job_id: str, data: bytes) -> None:
        """Content of one archived message, for the interface (base64)."""
        self._post(f"/jobs/{job_id}/fetch-complete", {"data": base64.b64encode(data).decode()})

    def server_backup_download(self, job_id: str, sink: Any) -> None:
        """Stream the encrypted archive of the server into ``sink`` (``write(bytes)``)."""
        try:
            with self._http.stream(
                "GET",
                f"/api/agent/jobs/{job_id}/server-backup",
                timeout=httpx.Timeout(60, read=900),
            ) as response:
                if response.status_code >= 400:
                    response.read()
                    raise ApiError(response.status_code, response.text[:200])
                for chunk in response.iter_bytes(1024 * 1024):
                    sink.write(chunk)
        except httpx.TransportError as exc:
            raise ApiError(0, f"download interrupted: {exc}") from exc

    def upgrade_offer(self, version: str) -> dict[str, Any] | None:
        """The agent package the server wants installed here, if any (reports ours)."""
        response = self._http.get("/api/agent/upgrade", params={"version": version})
        if response.status_code == 204:
            return None
        if response.status_code >= 400:
            raise ApiError(response.status_code, response.text[:200])
        result: dict[str, Any] = response.json()
        return result

    def upgrade_download(self, sink: Any) -> None:
        """Stream the offered package into ``sink`` (``write(bytes)``)."""
        try:
            with self._http.stream(
                "GET", "/api/agent/upgrade/package", timeout=httpx.Timeout(60, read=600)
            ) as response:
                if response.status_code >= 400:
                    response.read()
                    raise ApiError(response.status_code, response.text[:200])
                for chunk in response.iter_bytes(1024 * 1024):
                    sink.write(chunk)
        except httpx.TransportError as exc:
            raise ApiError(0, f"download interrupted: {exc}") from exc

    def upgrade_status(self, version: str, outcome: dict[str, Any]) -> None:
        self._post(
            "/upgrade-status",
            {"version": version, "ok": bool(outcome.get("ok")), "error": outcome.get("error")},
            retry=False,
        )

    def server_backup_complete(self, job_id: str, payload: dict[str, Any]) -> None:
        self._post(f"/jobs/{job_id}/server-backup-complete", payload)

    def release(self, job_id: str) -> None:
        """Hand a running job back (the agent is stopping): resumed at once, not counted."""
        self._post(f"/jobs/{job_id}/release", retry=False)

    def fail(self, job_id: str, error: str, retryable: bool) -> None:
        self._post(f"/jobs/{job_id}/fail", {"error": error[:2000], "retryable": retryable})

    def close(self) -> None:
        self._http.close()
