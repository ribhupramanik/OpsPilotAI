from fastapi import FastAPI

app = FastAPI(
    title="OpsPilot AI",
    description="Agentic incident investigation and remediation system",
    version="0.1.0",
)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {
        "status": "healthy",
        "service": "opspilot-api",
    }
