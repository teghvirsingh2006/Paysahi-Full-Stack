
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status
)
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.api.deps import get_current_user
from app.database.connection import get_db
from app.models.user import User
from app.schemas.auth import (
    UserRegister,
    UserResponse,
    TokenResponse
)
from app.core.security import (
    get_password_hash,
    verify_password,
    create_access_token
)


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"]
)


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED
)
def register_user(
    user_data: UserRegister,
    db: Session = Depends(get_db)
):
    """
    Register a new PaySahi customer.

    Passwords are hashed before database storage.
    New registrations receive the default CUSTOMER role.
    """

    existing_email = (
        db.query(User)
        .filter(User.email == str(user_data.email))
        .first()
    )

    if existing_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email address is already registered."
        )

    if user_data.phone_number:
        existing_phone = (
            db.query(User)
            .filter(User.phone_number == user_data.phone_number)
            .first()
        )

        if existing_phone:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Phone number is already registered."
            )

    new_user = User(
        full_name=user_data.full_name,
        email=str(user_data.email),
        hashed_password=get_password_hash(user_data.password),
        phone_number=user_data.phone_number
    )

    db.add(new_user)

    try:
        db.commit()
        db.refresh(new_user)

    except IntegrityError:
        db.rollback()

        duplicate_email = (
            db.query(User)
            .filter(User.email == str(user_data.email))
            .first()
        )

        if duplicate_email:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email address is already registered."
            )

        if user_data.phone_number:
            duplicate_phone = (
                db.query(User)
                .filter(User.phone_number == user_data.phone_number)
                .first()
            )

            if duplicate_phone:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Phone number is already registered."
                )

        raise

    return new_user


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK
)
def login_user(
    user_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db)
):
    """
    Authenticate a user using OAuth2 form credentials.

    The username field must contain the registered email.
    """

    user = (
        db.query(User)
        .filter(User.email == user_data.username)
        .first()
    )

    if not user or not verify_password(
        user_data.password,
        user.hashed_password
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"}
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated."
        )

    access_token = create_access_token(
        data={
            "sub": str(user.id),
            "role": user.role
        }
    )

    return {
        "access_token": access_token,
        "token_type": "bearer"
    }


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK
)
def get_my_profile(
    current_user: User = Depends(get_current_user)
):
    """
    Return the profile of the authenticated user.
    """

    return current_user
