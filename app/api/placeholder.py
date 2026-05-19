from fastapi import APIRouter

router = APIRouter(prefix="/api", tags=["placeholder"])

COMING_SOON = {"message": "Coming soon"}

# Reserved modules: performance, security, and future extensions
RESERVED_MODULES = (
    "performance",
    "security",
    "data-factory",
    "reports",
    "environments",
    "scheduler",
    "mobile",
)


def _coming_soon():
    return COMING_SOON


for _module in RESERVED_MODULES:
    router.add_api_route(
        f"/{_module}/placeholder",
        _coming_soon,
        methods=["GET"],
        name=f"{_module.replace('-', '_')}_placeholder",
    )
