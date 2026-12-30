from fastapi import APIRouter

from app.api.v1.agentiq import router as agentiq_router
from app.api.v1.assistant import router as assistant_router
from app.api.v1.auth import router as auth_router
from app.api.v1.cashiq import router as cashiq_router
from app.api.v1.customeriq import router as customeriq_router
from app.api.v1.customers import router as customers_router
from app.api.v1.demo import router as demo_router
from app.api.v1.disputes import router as disputes_router
from app.api.v1.imports import router as imports_router
from app.api.v1.invoices import router as invoices_router
from app.api.v1.marketing import router as marketing_router
from app.api.v1.operations import router as operations_router
from app.api.v1.orders import router as orders_router
from app.api.v1.overview import router as overview_router
from app.api.v1.payments import router as payments_router
from app.api.v1.phase4 import router as phase4_router
from app.api.v1.phase5 import router as phase5_router
from app.api.v1.planner import router as planner_router
from app.api.v1.predictiq import router as predictiq_router
from app.api.v1.recoveriq import router as recoveriq_router
from app.api.v1.reports import router as reports_router
from app.api.v1.simulator import router as simulator_router
from app.core.config import get_settings

router = APIRouter()


@router.get("/meta", tags=["system"])
def get_api_metadata() -> dict[str, str]:
    """Operational metadata endpoint for API v1."""
    settings = get_settings()
    return {
        "name": settings.app_name,
        "api_version": "v1",
        "environment": settings.app_env,
        "timezone": settings.default_timezone,
        "phase": "intelligent_collections",
    }


router.include_router(marketing_router)
router.include_router(auth_router)
router.include_router(overview_router)
router.include_router(customers_router)
router.include_router(invoices_router)
router.include_router(payments_router)
router.include_router(phase5_router)
router.include_router(imports_router)
router.include_router(predictiq_router)
router.include_router(customeriq_router)
router.include_router(cashiq_router)
router.include_router(agentiq_router)
router.include_router(operations_router)
router.include_router(disputes_router)
router.include_router(recoveriq_router)
router.include_router(simulator_router)
router.include_router(reports_router)
router.include_router(phase4_router)
router.include_router(planner_router)
router.include_router(orders_router)
router.include_router(assistant_router)
router.include_router(demo_router)
