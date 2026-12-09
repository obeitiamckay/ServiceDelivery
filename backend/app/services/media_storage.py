import hashlib
import uuid
from collections.abc import Iterator
from typing import BinaryIO

from sqlalchemy import LargeBinary, bindparam, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import MediaObject

INV_WRITE = 0x00020000
INV_READ = 0x00040000


class MediaTooLargeError(ValueError):
    pass


class MediaNotFoundError(LookupError):
    pass


class MediaStorageService:
    """Stores and streams binary images/videos directly inside PostgreSQL Large Objects."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.settings = get_settings()

    def store_stream(
        self,
        stream: BinaryIO,
        *,
        filename: str,
        mime_type: str,
        catalog_id: uuid.UUID | None = None,
        max_bytes_override: int | None = None,
    ) -> MediaObject:
        lo_oid = int(self.db.execute(text("SELECT lo_create(0)")).scalar_one())
        fd = int(
            self.db.execute(
                text("SELECT lo_open(:oid, :mode)"),
                {"oid": lo_oid, "mode": INV_READ | INV_WRITE},
            ).scalar_one()
        )

        hasher = hashlib.sha256()
        total_bytes = 0
        chunk_size = self.settings.media_chunk_size
        max_bytes = max_bytes_override if max_bytes_override is not None else self.settings.max_media_upload_bytes
        write_stmt = text("SELECT lowrite(:fd, :data)").bindparams(
            bindparam("data", type_=LargeBinary)
        )

        try:
            while True:
                chunk = stream.read(chunk_size)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise MediaTooLargeError(
                        f"El archivo excede el límite máximo permitido de {max_bytes} bytes"
                    )
                hasher.update(chunk)
                self.db.execute(write_stmt, {"fd": fd, "data": chunk})
        finally:
            self.db.execute(text("SELECT lo_close(:fd)"), {"fd": fd})

        media = MediaObject(
            catalog_id=catalog_id,
            lo_oid=lo_oid,
            filename=filename,
            mime_type=mime_type,
            size_bytes=total_bytes,
            sha256=hasher.hexdigest(),
        )
        self.db.add(media)
        self.db.flush()
        return media

    def get_metadata(self, media_id: uuid.UUID) -> MediaObject:
        media = self.db.scalar(select(MediaObject).where(MediaObject.id == media_id))
        if media is None:
            raise MediaNotFoundError(f"MediaObject {media_id} no encontrado")
        return media

    def iter_chunks(self, media: MediaObject) -> Iterator[bytes]:
        fd = int(
            self.db.execute(
                text("SELECT lo_open(:oid, :mode)"),
                {"oid": media.lo_oid, "mode": INV_READ},
            ).scalar_one()
        )
        chunk_size = self.settings.media_chunk_size
        try:
            while True:
                chunk = self.db.execute(
                    text("SELECT loread(:fd, :length)"),
                    {"fd": fd, "length": chunk_size},
                ).scalar_one()
                if not chunk:
                    break
                yield bytes(chunk)
        finally:
            self.db.execute(text("SELECT lo_close(:fd)"), {"fd": fd})

    def delete(self, media_id: uuid.UUID) -> None:
        media = self.get_metadata(media_id)
        self.db.execute(text("SELECT lo_unlink(:oid)"), {"oid": media.lo_oid})
        self.db.delete(media)
        self.db.flush()
