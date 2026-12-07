# Shared store dependency (issue #20): one get_store object so every API router and the
# tests' dependency_overrides key on the same function. AVC_STORE is a GCS bucket
# ("gs://bucket") or a local directory with the same layout.

import os
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from store import Store


def store_root() -> str:
    return os.environ.get("AVC_STORE", "ml/data/pipeline")


@lru_cache(maxsize=4)
def _store_for(root: str) -> Store:
    return Store(root)


def get_store() -> Store:
    return _store_for(store_root())


StoreDep = Annotated[Store, Depends(get_store)]
