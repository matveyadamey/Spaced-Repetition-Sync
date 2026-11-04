from aiogram import Router

from .decks import router as decks_router
from .errors import on_error
from .errors import router as errors_router
from .onboarding import router as onboarding_router
from .pro import router as pro_router
from .review import router as review_router
from .settings import router as settings_router
from .start import router as start_router

router = Router()


# pro_router идёт первым: платежи и /paysupport должны работать в любом FSM-состоянии
router.include_routers(
    pro_router,
    start_router,
    onboarding_router,
    decks_router,
    review_router,
    settings_router,
    errors_router,
)
router.errors.register(on_error)
