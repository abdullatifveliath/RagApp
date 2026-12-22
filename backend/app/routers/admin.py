"""Admin-only user management: list accounts and delete them.

Only the account whose email matches ADMIN_EMAIL can call these (see get_admin_user).
"""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import get_admin_user
from app.db import get_db
from app.models import AuthSession, Conversation, Document, User
from app.schemas import AdminUserOut, UserOut
from app.services.vectorstore import VectorStore, get_vector_store

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(get_admin_user)])


def _count_by_user(db: Session, model) -> dict[str, int]:
    rows = db.execute(select(model.user_id, func.count()).group_by(model.user_id))
    return {user_id: n for user_id, n in rows}


@router.get("/users", response_model=list[AdminUserOut])
def list_users(db: Session = Depends(get_db)):
    docs = _count_by_user(db, Document)
    convs = _count_by_user(db, Conversation)
    users = db.scalars(select(User).order_by(User.created_at.desc())).all()
    return [
        AdminUserOut(
            **UserOut.model_validate(u).model_dump(),
            num_documents=docs.get(u.id, 0),
            num_conversations=convs.get(u.id, 0),
        )
        for u in users
    ]


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: str,
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
    store: VectorStore = Depends(get_vector_store),
):
    """Delete an account and everything it owns: documents (files on disk and their
    searchable chunks), chats with their messages, and logins."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    if user.id == admin.id:
        raise HTTPException(400, "You can't delete your own admin account")

    # Deleted one by one rather than relying on the database's ON DELETE CASCADE, because the
    # uploaded files live on disk, outside Postgres, and must go too.
    for doc in db.scalars(select(Document).where(Document.user_id == user.id)):
        store.delete_document(doc.id)
        Path(doc.stored_path).unlink(missing_ok=True)
        db.delete(doc)
    for conv in db.scalars(select(Conversation).where(Conversation.user_id == user.id)):
        db.delete(conv)  # its messages go with it (cascade on the relationship)
    for session in db.scalars(select(AuthSession).where(AuthSession.user_id == user.id)):
        db.delete(session)
    db.delete(user)
    db.commit()
