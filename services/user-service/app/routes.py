from fastapi import APIRouter, Depends

from common.auth import get_authenticated_user
from database.models import User

from .schemas import UserResponse

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("/me", response_model=UserResponse)
def current_user(user: User = Depends(get_authenticated_user)) -> UserResponse:
    return UserResponse.model_validate(user)