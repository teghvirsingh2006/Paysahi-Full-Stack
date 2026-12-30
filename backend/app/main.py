
from fastapi import FastAPI

from app.api.auth import router as auth_router
from app.api.transactions import router as transactions_router
from app.api.payments import router as payments_router
from app.api.recovery import router as recovery_router


app = FastAPI(
    title="PaySahi API",
    description="Failed UPI Payment Management and Recovery Platform",
    version="1.0.0",
)


# Register API routers
app.include_router(auth_router)
app.include_router(transactions_router)
app.include_router(payments_router)
app.include_router(recovery_router)


@app.get("/")
def root():
    return {
        "message": "Welcome to PaySahi API",
        "status": "running",
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "application": "PaySahi",
    }
