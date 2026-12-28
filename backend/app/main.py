
from fastapi import FastAPI

app = FastAPI(
    title="PaySahi API",
    description="Failed UPI Payment Management and Recovery Platform",
    version="1.0.0"
)


@app.get("/")
def root():
    return {
        "message": "Welcome to PaySahi API",
        "status": "running"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "application": "PaySahi"
    }
