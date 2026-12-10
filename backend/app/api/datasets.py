from datetime import date, datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import transaction
from app.storage import delete_stored
from app.utils import slugify

router = APIRouter(prefix="/datasets", tags=["datasets"])


class DatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)


class Dataset(BaseModel):
    id: int
    name: str
    slug: str
    description: str | None
    created_at: datetime
    file_count: int = 0
    latest_snapshot: date | None = None


_LIST_SQL = """
    SELECT d.id, d.name, d.slug, d.description, d.created_at,
           count(f.id) AS file_count, max(f.snapshot_date) AS latest_snapshot
    FROM datasets d
    LEFT JOIN files f ON f.dataset_id = d.id AND f.scope = 'drive'
    {where}
    GROUP BY d.id
    ORDER BY d.name
"""


@router.get("", response_model=list[Dataset])
def list_datasets() -> list[dict]:
    with transaction() as conn:
        return [dict(r) for r in conn.execute(text(_LIST_SQL.format(where=""))).mappings()]


@router.post("", response_model=Dataset, status_code=201)
def create_dataset(body: DatasetCreate) -> dict:
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Dataset name is required")
    try:
        with transaction() as conn:
            new_id = conn.execute(
                text("INSERT INTO datasets (name, slug, description) VALUES (:n, :s, :d) RETURNING id"),
                {"n": name, "s": slugify(name), "d": body.description},
            ).scalar_one()
    except IntegrityError:
        raise HTTPException(409, f"A dataset named '{name}' (or a very similar name) already exists")
    return get_dataset(new_id)


@router.get("/{dataset_id}", response_model=Dataset)
def get_dataset(dataset_id: int) -> dict:
    with transaction() as conn:
        row = conn.execute(
            text(_LIST_SQL.format(where="WHERE d.id = :id")), {"id": dataset_id}
        ).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Dataset not found")
    return dict(row)


@router.delete("/{dataset_id}", status_code=204)
def delete_dataset(dataset_id: int) -> None:
    with transaction() as conn:
        paths = conn.execute(
            text("SELECT storage_path FROM files WHERE dataset_id = :id"), {"id": dataset_id}
        ).scalars().all()
        deleted = conn.execute(text("DELETE FROM datasets WHERE id = :id"), {"id": dataset_id}).rowcount
    if not deleted:
        raise HTTPException(404, "Dataset not found")
    for p in paths:
        delete_stored(p)
