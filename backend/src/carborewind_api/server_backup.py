"""Encrypted backup of the CarboRewind server itself, and its restoration on a new install.

What is saved: every table of the database (the catalogue of the mailbox backups, users,
settings, audit trail…), the server's ``.env`` (secrets), its ``tls/`` directory (HTTPS
certificate and local authority) and the agents' certificate authority (``pki``). With the
archive and its key, ``install-server.sh --restore`` rebuilds the same server on a new VM:
the agents reconnect by themselves and every mailbox backup stays restorable.

Where: the API produces the archive as a stream; the agent of the Carbonio server
downloads it (mutual TLS) into ``<repository>/server/`` on NAS 01, and the copy 02
replication mirrors it onto NAS 02 when one is configured. The newest ``keep`` archives
are kept.

Encryption (format ``CRSB1``): X25519 + HKDF-SHA256 + AES-256-GCM. The server keeps only
the **public** key; the private key is shown once in the interface, at its creation, and
is needed to restore. Neither the server, the agent, nor the NAS can read an archive.

    header  = "CRSB1\\n" | key id (8) | ephemeral public key (32) | nonce (12)
              | wrapped data key (48) | base nonce (8)
    chunk   = flag (1: 0 = more, 1 = last) | length (4, big endian) | AES-GCM(chunk)
              nonce = base nonce | counter (4), AAD = header | flag | counter
    plain   = gzip( entries ), entry = "E" | name length (2) | name
              | data blocks (length (4) | bytes) | 0 (4); then "Z"

A missing last chunk (cut file), a reordered or altered chunk, or the wrong key is detected.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import struct
import zlib
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Any

import psycopg
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from psycopg import sql
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .config import Settings
from .db.models import AppSetting, Base, Job, JobKind, JobStatus
from .notifications import notify
from .scheduling import Cron, CronError, zone

KEY = "server_backup"
MAGIC = b"CRSB1\n"
HEADER_LEN = len(MAGIC) + 8 + 32 + 12 + 48 + 8
CHUNK = 1024 * 1024
KEY_PREFIX = "crsbk1_"
INFO = b"carborewind server backup v1"
PENDING = (JobStatus.QUEUED, JobStatus.RUNNING)
# A job nobody took (agent stopped, Carbonio down) is failed and notified after this.
STALE = timedelta(hours=6)
# Not worth restoring: sessions are forced to log in again.
SKIPPED_TABLES = {"user_sessions"}
FORMAT_VERSION = 1


class ServerBackupError(Exception):
    pass


# --------------------------------------------------------------------------- keys


def _key_id(public: bytes) -> bytes:
    return hashlib.sha256(public).digest()[:8]


def new_key() -> tuple[str, str, str]:
    """(private key for the person, public key to store, key id), all text."""
    private = X25519PrivateKey.generate()
    raw_private = private.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    raw_public = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    text = KEY_PREFIX + base64.urlsafe_b64encode(raw_private).decode().rstrip("=")
    return text, base64.b64encode(raw_public).decode(), _key_id(raw_public).hex()


def parse_private(text: str) -> X25519PrivateKey:
    value = "".join(text.split())
    if not value.startswith(KEY_PREFIX):
        raise ServerBackupError(
            f"not a CarboRewind server backup key (it starts with {KEY_PREFIX})"
        )
    body = value[len(KEY_PREFIX) :]
    try:
        raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    except ValueError as exc:
        raise ServerBackupError("the key is damaged (invalid characters)") from exc
    if len(raw) != 32:
        raise ServerBackupError("the key is damaged (wrong length)")
    return X25519PrivateKey.from_private_bytes(raw)


def _kek(shared: bytes, ephemeral: bytes, recipient: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=ephemeral + recipient, info=INFO).derive(
        shared
    )


# --------------------------------------------------------------------------- encryption


class Encryptor:
    """Turns plaintext into the encrypted archive, chunk by chunk."""

    def __init__(self, public_b64: str) -> None:
        recipient = base64.b64decode(public_b64)
        ephemeral = X25519PrivateKey.generate()
        eph_pub = ephemeral.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        shared = ephemeral.exchange(X25519PublicKey.from_public_bytes(recipient))
        kek = _kek(shared, eph_pub, recipient)
        data_key = AESGCM.generate_key(bit_length=256)
        wrap_nonce = os.urandom(12)
        prefix = MAGIC + _key_id(recipient) + eph_pub + wrap_nonce
        wrapped = AESGCM(kek).encrypt(wrap_nonce, data_key, prefix)
        self.header = prefix + wrapped + os.urandom(8)
        self._aead = AESGCM(data_key)
        self._base = self.header[-8:]
        self._counter = 0
        self._buffer = bytearray()
        self._done = False

    def _seal(self, data: bytes, last: bool) -> bytes:
        flag = b"\x01" if last else b"\x00"
        counter = struct.pack(">I", self._counter)
        self._counter += 1
        sealed = self._aead.encrypt(self._base + counter, data, self.header + flag + counter)
        return flag + struct.pack(">I", len(sealed)) + sealed

    def update(self, data: bytes) -> bytes:
        self._buffer += data
        out = bytearray()
        while len(self._buffer) > CHUNK:
            out += self._seal(bytes(self._buffer[:CHUNK]), last=False)
            del self._buffer[:CHUNK]
        return bytes(out)

    def finish(self) -> bytes:
        if self._done:
            return b""
        self._done = True
        return self._seal(bytes(self._buffer), last=True)


def decrypt(source: IO[bytes], private: X25519PrivateKey) -> Iterator[bytes]:
    """Plaintext chunks of an archive; raises ServerBackupError on any damage."""
    header = source.read(HEADER_LEN)
    if len(header) < HEADER_LEN or not header.startswith(MAGIC):
        raise ServerBackupError("not a CarboRewind server backup (CRSB1)")
    pos = len(MAGIC)
    key_id, pos = header[pos : pos + 8], pos + 8
    eph_pub, pos = header[pos : pos + 32], pos + 32
    wrap_nonce, pos = header[pos : pos + 12], pos + 12
    wrapped, pos = header[pos : pos + 48], pos + 48
    base = header[pos : pos + 8]
    recipient = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    if _key_id(recipient) != key_id:
        raise ServerBackupError(
            f"this archive was made with another key (key id {key_id.hex()}, "
            f"yours is {_key_id(recipient).hex()})"
        )
    kek = _kek(private.exchange(X25519PublicKey.from_public_bytes(eph_pub)), eph_pub, recipient)
    try:
        data_key = AESGCM(kek).decrypt(wrap_nonce, wrapped, header[: len(MAGIC) + 8 + 32 + 12])
    except Exception as exc:
        raise ServerBackupError("the archive header is damaged") from exc
    aead = AESGCM(data_key)
    counter = 0
    while True:
        head = source.read(5)
        if len(head) < 5:
            raise ServerBackupError("the archive is truncated (last part missing)")
        flag, length = head[:1], struct.unpack(">I", head[1:])[0]
        sealed = source.read(length)
        if len(sealed) < length or flag not in (b"\x00", b"\x01"):
            raise ServerBackupError("the archive is truncated or damaged")
        packed = struct.pack(">I", counter)
        try:
            plain = aead.decrypt(base + packed, sealed, header + flag + packed)
        except Exception as exc:
            raise ServerBackupError(f"the archive is damaged (part {counter})") from exc
        counter += 1
        if plain:
            yield plain
        if flag == b"\x01":
            if source.read(1):
                raise ServerBackupError("unexpected data after the end of the archive")
            return


# --------------------------------------------------------------------------- container


def _entry_start(name: str) -> bytes:
    raw = name.encode()
    return b"E" + struct.pack(">H", len(raw)) + raw


def _block(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + data


END_ENTRY = struct.pack(">I", 0)


class _Writer:
    """Compresses then encrypts what is written; ``take()`` returns the bytes ready."""

    def __init__(self, public_b64: str) -> None:
        self._enc = Encryptor(public_b64)
        self._zip = zlib.compressobj(6, zlib.DEFLATED, 31)
        self._out = bytearray(self._enc.header)

    def write(self, data: bytes) -> None:
        if data:
            self._out += self._enc.update(self._zip.compress(data))

    def entry(self, name: str, data: bytes) -> None:
        self.write(_entry_start(name))
        for i in range(0, len(data), CHUNK):
            self.write(_block(data[i : i + CHUNK]))
        self.write(END_ENTRY)

    def close(self) -> None:
        self.write(b"Z")
        self._out += self._enc.update(self._zip.flush())
        self._out += self._enc.finish()

    def take(self) -> bytes:
        out = bytes(self._out)
        self._out.clear()
        return out


class _Reader:
    """Reads entries from the decrypted, decompressed stream."""

    def __init__(self, chunks: Iterator[bytes]) -> None:
        self._chunks = chunks
        self._unzip = zlib.decompressobj(31)
        self._buf = bytearray()

    def _fill(self, size: int) -> None:
        while len(self._buf) < size:
            chunk = next(self._chunks, None)
            if chunk is None:
                self._buf += self._unzip.flush()
                if len(self._buf) < size:
                    raise ServerBackupError("the archive content is truncated")
                return
            self._buf += self._unzip.decompress(chunk)

    def read(self, size: int) -> bytes:
        self._fill(size)
        out = bytes(self._buf[:size])
        del self._buf[:size]
        return out

    def entries(self) -> Iterator[tuple[str, Iterator[bytes]]]:
        while True:
            kind = self.read(1)
            if kind == b"Z":
                return
            if kind != b"E":
                raise ServerBackupError("the archive content is damaged")
            (length,) = struct.unpack(">H", self.read(2))
            name = self.read(length).decode()

            def blocks() -> Iterator[bytes]:
                while True:
                    (size,) = struct.unpack(">I", self.read(4))
                    if size == 0:
                        return
                    yield self.read(size)

            body = blocks()
            yield name, body
            for _ in body:  # skip what the caller did not read
                pass


# --------------------------------------------------------------------------- production


def _plain_url(settings: Settings) -> str:
    if settings.database_url is None:
        raise ServerBackupError("CARBOREWIND_DATABASE_URL is not set")
    return settings.database_url.get_secret_value().replace(
        "postgresql+psycopg://", "postgresql://"
    )


def _files(root: Path, prefix: str) -> list[tuple[str, Path]]:
    if not root.is_dir():
        return []
    out = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            out.append((f"{prefix}/{path.relative_to(root).as_posix()}", path))
    return out


def tables() -> list[str]:
    return [t.name for t in Base.metadata.sorted_tables if t.name not in SKIPPED_TABLES]


async def _columns(conn: psycopg.AsyncConnection[Any], table: str) -> list[str]:
    cur = await conn.execute(
        "SELECT attname FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 "
        "AND NOT attisdropped AND attgenerated = '' ORDER BY attnum",
        (table,),
    )
    return [str(r[0]) for r in await cur.fetchall()]


def _cols(columns: list[str]) -> sql.Composable:
    return sql.SQL(", ").join(sql.Identifier(c) for c in columns)


async def produce(settings: Settings, public_b64: str, now: datetime) -> AsyncIterator[bytes]:
    """The encrypted archive, as a stream (one consistent snapshot of the database)."""
    state = settings.server_state_dir
    if not (state / "env").is_file():
        raise ServerBackupError(
            f"{state}/env is missing: re-run install-server.sh to copy the server's .env there"
        )
    writer = _Writer(public_b64)
    names = tables()
    async with await psycopg.AsyncConnection.connect(_plain_url(settings)) as conn:
        await conn.set_isolation_level(psycopg.IsolationLevel.REPEATABLE_READ)
        await conn.set_read_only(True)
        async with conn.transaction():
            row = await (await conn.execute("SELECT version_num FROM alembic_version")).fetchone()
            revision = str(row[0]) if row else None
            columns = {t: await _columns(conn, t) for t in names}
            manifest = {
                "format": FORMAT_VERSION,
                "created_at": now.isoformat(),
                "revision": revision,
                "tables": [{"name": t, "columns": columns[t]} for t in names],
            }
            writer.entry("manifest.json", json.dumps(manifest).encode())
            files = [("env", state / "env"), *_files(state / "tls", "tls")]
            if (state / "agent-signing.key").is_file():  # signs the agent updates
                files.append(("agent-signing.key", state / "agent-signing.key"))
            if (state / "carbonio-ssh.key").is_file():  # root SSH to the Carbonio servers
                files.append(("carbonio-ssh.key", state / "carbonio-ssh.key"))
            files += _files(settings.pki_dir, "pki")
            for name, path in files:
                writer.entry(name, path.read_bytes())
            yield writer.take()
            for table in names:
                writer.write(_entry_start(f"db/{table}"))
                query = sql.SQL("COPY {} ({}) TO STDOUT").format(
                    sql.Identifier(table), _cols(columns[table])
                )
                async with conn.cursor().copy(query) as copy:
                    async for data in copy:
                        writer.write(_block(bytes(data)))
                        out = writer.take()
                        if len(out) >= CHUNK:
                            yield out
                writer.write(END_ENTRY)
                out = writer.take()
                if out:
                    yield out
    writer.close()
    yield writer.take()


# --------------------------------------------------------------------------- restoration


def unpack(archive: Path, key_text: str, dest: Path) -> dict[str, Any]:
    """Decrypt ``archive`` into ``dest`` (files 0600): env, tls/, pki/, db/, manifest.json."""
    private = parse_private(key_text)
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    manifest: dict[str, Any] | None = None
    with archive.open("rb") as source:
        for name, blocks in _Reader(decrypt(source, private)).entries():
            parts = Path(name).parts
            if not parts or ".." in parts or Path(name).is_absolute():
                raise ServerBackupError(f"unsafe name in the archive: {name!r}")
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with open(target, "wb", opener=lambda p, f: os.open(p, f, 0o600)) as out:
                for block in blocks:
                    out.write(block)
            if name == "manifest.json":
                manifest = json.loads(target.read_text())
    if manifest is None:
        raise ServerBackupError("the archive has no manifest")
    return manifest


def _alembic(url: str, revision: str, ini: Path) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ini))
    cfg.attributes["url"] = url
    command.upgrade(cfg, revision)


def alembic_ini() -> Path:
    for candidate in (
        Path(os.environ.get("CARBOREWIND_ALEMBIC_INI", "")),
        Path.cwd() / "alembic.ini",
        Path(__file__).resolve().parents[2] / "alembic.ini",
    ):
        if candidate.name == "alembic.ini" and candidate.is_file():
            return candidate
    raise ServerBackupError("alembic.ini not found (set CARBOREWIND_ALEMBIC_INI)")


def load(
    unpacked: Path,
    url: str,
    pki_dir: Path,
    *,
    ini: Path | None = None,
    log: Callable[[str], None] = print,
) -> dict[str, int]:
    """Load an unpacked archive into an EMPTY database, then bring it to the current schema.

    ``url``: ``postgresql+psycopg://…`` (SQLAlchemy form, as in CARBOREWIND_DATABASE_URL).
    """
    manifest = json.loads((unpacked / "manifest.json").read_text())
    ini = ini or alembic_ini()
    plain = url.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(plain) as conn:
        exists = conn.execute("SELECT to_regclass('alembic_version') IS NOT NULL").fetchone()
        if exists and exists[0]:
            for t in tables():
                query = sql.SQL("SELECT EXISTS (SELECT 1 FROM {})").format(sql.Identifier(t))
                if conn.execute(query).fetchone() == (True,):
                    raise ServerBackupError(
                        f"the database is not empty (table {t}): restore only into a new "
                        "installation"
                    )
            current = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            if current and manifest["revision"] and current[0] != manifest["revision"]:
                # Empty database: go back to the archive's schema, it is loaded there.
                from alembic import command
                from alembic.config import Config

                cfg = Config(str(ini))
                cfg.attributes["url"] = url
                command.downgrade(cfg, manifest["revision"])
    if manifest["revision"]:
        _alembic(url, manifest["revision"], ini)
    counts: dict[str, int] = {}
    known = set(tables())
    with psycopg.connect(plain) as conn, conn.transaction():
        for table in manifest["tables"]:
            name, cols = str(table["name"]), [str(c) for c in table["columns"]]
            path = unpacked / "db" / name
            if name not in known:
                raise ServerBackupError(f"unknown table in the archive: {name!r}")
            if not path.is_file():
                continue
            query = sql.SQL("COPY {} ({}) FROM STDIN").format(sql.Identifier(name), _cols(cols))
            with conn.cursor().copy(query) as copy, path.open("rb") as data:
                while block := data.read(CHUNK):
                    copy.write(block)
            row = conn.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(name))
            ).fetchone()
            counts[name] = int(row[0]) if row else 0
            # Identity columns: continue after the restored values.
            for (column,) in conn.execute(
                "SELECT attname FROM pg_attribute WHERE attrelid = %s::regclass "
                "AND attidentity <> '' AND NOT attisdropped",
                (name,),
            ).fetchall():
                conn.execute(
                    sql.SQL(
                        "SELECT setval(pg_get_serial_sequence(%s, %s), "
                        "COALESCE((SELECT max({}) FROM {}), 0) + 1, false)"
                    ).format(sql.Identifier(column), sql.Identifier(name)),
                    (name, column),
                )
            log(f"  {name}: {counts[name]} row(s)")
    _alembic(url, "head", ini)
    pki_src = unpacked / "pki"
    if pki_src.is_dir():
        pki_dir.mkdir(parents=True, exist_ok=True)
        for path in sorted(pki_src.rglob("*")):
            if path.is_file():
                target = pki_dir / path.relative_to(pki_src)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
                os.chmod(target, 0o644 if target.suffix == ".crt" else 0o600)
        log(f"  agents' certificate authority restored into {pki_dir}")
    return counts


# --------------------------------------------------------------------------- settings


@dataclass
class ServerBackupSettings:
    enabled: bool = False
    schedule: str = "20 2 * * *"  # every day at 02:20
    timezone: str = "UTC"
    keep: int = 14
    public_key: str | None = None
    key_id: str | None = None
    key_created_at: str | None = None
    last_slot: str | None = None
    last: dict[str, Any] | None = None

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> ServerBackupSettings:
        out = cls()
        for key, value in (data or {}).items():
            if hasattr(out, key):
                setattr(out, key, value)
        return out


async def load_settings(db: AsyncSession) -> ServerBackupSettings:
    row = await db.get(AppSetting, KEY)
    return ServerBackupSettings.from_json(dict(row.value) if row else None)


async def save_settings(db: AsyncSession, cfg: ServerBackupSettings) -> None:
    value = asdict(cfg)
    await db.execute(
        insert(AppSetting)
        .values(key=KEY, value=value, updated_at=func.now())
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": value, "updated_at": func.now()}
        )
    )


async def pending(db: AsyncSession) -> Job | None:
    return await db.scalar(
        select(Job).where(Job.kind == JobKind.SERVER_BACKUP, Job.status.in_(PENDING)).limit(1)
    )


async def enqueue(
    db: AsyncSession, cfg: ServerBackupSettings, created_by: Any = None, now: datetime | None = None
) -> Job:
    if not cfg.public_key:
        raise ServerBackupError("create the encryption key first")
    if await pending(db) is not None:
        raise ServerBackupError("a server backup is already queued or running")
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
    job = Job(
        kind=JobKind.SERVER_BACKUP,
        status=JobStatus.QUEUED,
        created_by=created_by,
        priority=90,
        max_attempts=3,
        params={"keep": cfg.keep, "name": f"carborewind-{stamp}.crsb", "key_id": cfg.key_id},
    )
    db.add(job)
    await db.flush()
    return job


async def enqueue_due(db: AsyncSession, now: datetime) -> int:
    """From the scheduler: one backup per cron slot; a job nobody took is failed."""
    stale = await db.scalar(
        select(Job).where(
            Job.kind == JobKind.SERVER_BACKUP,
            Job.status == JobStatus.QUEUED,
            Job.created_at < now - STALE,
        )
    )
    if stale is not None:
        stale.status, stale.finished_at = JobStatus.FAILED, now
        stale.error = "no agent took the server backup (agent stopped or NAS unavailable?)"
        await record_failure(db, stale)
    cfg = await load_settings(db)
    if not cfg.enabled or not cfg.public_key:
        return 0
    try:
        cron, tz = Cron.parse(cfg.schedule), zone(cfg.timezone)
    except CronError:
        return 0
    if cfg.last_slot is None:  # just enabled: wait for the next slot
        cfg.last_slot = now.isoformat()
        await save_settings(db, cfg)
        return 0
    slot = cron.last_slot(datetime.fromisoformat(cfg.last_slot), now, tz)
    if slot is None:
        return 0
    cfg.last_slot = slot.astimezone(UTC).isoformat()
    await save_settings(db, cfg)
    try:
        await enqueue(db, cfg, None, now)
    except ServerBackupError:
        return 0
    return 1


async def record_success(db: AsyncSession, job: Job, result: dict[str, Any]) -> None:
    cfg = await load_settings(db)
    cfg.last = {
        "status": "succeeded",
        "at": datetime.now(UTC).isoformat(),
        "job_id": str(job.id),
        **{k: result.get(k) for k in ("file", "bytes", "sha256", "location", "kept", "deleted")},
    }
    await save_settings(db, cfg)


async def record_failure(db: AsyncSession, job: Job) -> None:
    cfg = await load_settings(db)
    cfg.last = {
        "status": "failed",
        "at": datetime.now(UTC).isoformat(),
        "job_id": str(job.id),
        "error": job.error,
    }
    await save_settings(db, cfg)
    await notify(
        db,
        "job_failed",
        kind="server_backup",
        account="CarboRewind",
        error=job.error or "?",
        job=str(job.id),
    )
