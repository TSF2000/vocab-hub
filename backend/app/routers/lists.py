# -*- coding: utf-8 -*-
"""Lists router."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from .. import crud

router = APIRouter(prefix="/api/lists", tags=["lists"])


@router.get("")
def get_lists(db: Session = Depends(get_db)):
    return crud.get_lists(db)
