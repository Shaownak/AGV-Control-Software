"""Administration: backup download (P4.3). Restore is CLI-only (`fcs-server restore`), with the backend
stopped."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response, status

from .. import backup
from ..config import config_path
from .deps import AdminDep, StateDep

router = APIRouter()


@router.get("/admin/backup", response_class=Response, responses={200: {"content": {"application/zip": {}}}})
def download_backup(p: AdminDep, st: StateDep) -> Response:
    """Backup zip (database, JWT secret, config file, manifest with checksums). Audited."""
    from ..app import VERSION

    try:
        data, info = backup.create_bytes(st.settings, config_path(), VERSION)
    except backup.BackupError as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, str(exc)) from exc
    st.store.audit(
        p.username,
        p.role.value,
        "backup_download",
        params={"bytes": len(data), "schema_revision": info.schema_revision},
    )
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{backup.default_name(info.created)}"'},
    )
