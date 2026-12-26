"""Backups whose manifest disappeared from the repository.

The integrity check only reads the files that are there: a file deleted outside CarboRewind
(clean-up rule of the NAS, repository started again) would go unnoticed and the backup would
still be offered for restore. So the check of copy 1 also receives the list of the manifests
the repository should hold and reports the missing ones. Their snapshots become ``lost``: no
longer restorable, no longer counted, kept in the list until retention drops them. If a later
check finds the manifest again (share restored from a snapshot of the NAS), the snapshot gets
its former status back.
"""

from __future__ import annotations

import uuid
from collections import defaultdict

from sqlalchemy import func, literal, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import Account, AccountStatus, Snapshot, SnapshotStatus
from .notifications import notify

KEPT = (SnapshotStatus.COMPLETE, SnapshotStatus.PARTIAL)
_BATCH = 10_000


async def expected(db: AsyncSession) -> dict[str, list[str]]:
    """Snapshots whose manifest should be in the repository, by account directory.

    The directory comes from where the manifest was written: the Carbonio id of an account
    changes when it is deleted and created again.
    """
    rows = await db.execute(
        select(Snapshot.manifest_ref, Account.carbonio_id, Snapshot.id)
        .join(Account, Account.id == Snapshot.account_id)
        .where(Snapshot.status.in_((*KEPT, SnapshotStatus.LOST)))
    )
    out: dict[str, list[str]] = defaultdict(list)
    for ref, carbonio_id, snapshot_id in rows:
        parts = ref.split("/")
        directory = parts[1] if len(parts) == 3 and parts[0] == "manifests" else carbonio_id
        out[directory].append(str(snapshot_id))
    return dict(out)


async def record(db: AsyncSession, missing: set[uuid.UUID]) -> tuple[int, int]:
    """Mark the missing snapshots lost and the found ones usable again: (lost, found)."""
    lost: list[uuid.UUID] = []
    ids = sorted(missing)
    for start in range(0, len(ids), _BATCH):
        lost += await db.scalars(
            update(Snapshot)
            .where(Snapshot.id.in_(ids[start : start + _BATCH]), Snapshot.status.in_(KEPT))
            .values(lost_from=Snapshot.status, status=SnapshotStatus.LOST)
            .returning(Snapshot.id),
            execution_options={"synchronize_session": False},
        )
    # Every lost snapshot was in the list given to the agent.
    known = await db.scalars(select(Snapshot.id).where(Snapshot.status == SnapshotStatus.LOST))
    found = sorted(set(known) - missing)
    complete = literal(SnapshotStatus.COMPLETE, Snapshot.status.type)
    for start in range(0, len(found), _BATCH):
        await db.execute(
            update(Snapshot)
            .where(Snapshot.id.in_(found[start : start + _BATCH]))
            .values(status=func.coalesce(Snapshot.lost_from, complete), lost_from=None),
            execution_options={"synchronize_session": False},
        )
    if lost:
        await _tell(db, lost)
    return len(lost), len(found)


async def _tell(db: AsyncSession, lost: list[uuid.UUID]) -> None:
    accounts: set[uuid.UUID] = set()
    dates = []
    for start in range(0, len(lost), _BATCH):
        rows = await db.execute(
            select(Snapshot.account_id, func.min(Snapshot.taken_at), func.max(Snapshot.taken_at))
            .where(Snapshot.id.in_(lost[start : start + _BATCH]))
            .group_by(Snapshot.account_id)
        )
        for account_id, first, last in rows:
            accounts.add(account_id)
            dates += [first, last]
    usable = select(Snapshot.account_id).where(Snapshot.status.in_(KEPT))
    without = (
        select(func.count())
        .select_from(Account)
        .where(Account.id.in_(accounts), Account.id.not_in(usable))
    )
    await notify(
        db,
        "integrity_lost",
        count=len(lost),
        accounts=len(accounts),
        first=min(dates),
        last=max(dates),
        without=await db.scalar(without.where(Account.status != AccountStatus.DELETED)) or 0,
        without_deleted=await db.scalar(without.where(Account.status == AccountStatus.DELETED))
        or 0,
    )
