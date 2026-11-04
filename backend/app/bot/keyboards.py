from aiogram.types import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup

from app.services.clock import utc_offset_label
from app.services.deck_service import NO_DECK_LABEL
from app.services.sm2 import apply_sm2


# --- КЛАВИАТУРЫ РЕЖИМА ПОВТОРЕНИЯ ---
def show_answer_keyboard(session_id: str, card_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Показать ответ",
                    callback_data=f"review:{session_id}:{card_id}:show",
                )
            ],
            [InlineKeyboardButton(text="◀️ Назад в главное меню", callback_data="back_to_main")],
        ]
    )


def _rate_label(name: str, q: int, progress) -> str:
    if progress is None:
        return name
    next_review = apply_sm2(
        q=q,
        interval=progress.interval,
        ease_factor=progress.ease_factor,
        repetition=progress.repetition,
    )
    return f"{name} · {next_review.interval} дн."


def rate_keyboard(session_id: str, card_id: int, progress=None) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=_rate_label("Не вспомнил", 1, progress),
                    callback_data=f"review:{session_id}:{card_id}:rate:1",
                )
            ],
            [
                InlineKeyboardButton(
                    text=_rate_label("Сложно", 2, progress),
                    callback_data=f"review:{session_id}:{card_id}:rate:2",
                )
            ],
            [
                InlineKeyboardButton(
                    text=_rate_label("Средне", 3, progress),
                    callback_data=f"review:{session_id}:{card_id}:rate:3",
                )
            ],
            [
                InlineKeyboardButton(
                    text=_rate_label("Легко", 5, progress),
                    callback_data=f"review:{session_id}:{card_id}:rate:5",
                )
            ],
            [InlineKeyboardButton(text="◀️ Назад в главное меню", callback_data="back_to_main")],
        ]
    )


def reset_confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Подтвердить сброс", callback_data="reset:confirm"),
                InlineKeyboardButton(text="Отмена", callback_data="reset:cancel"),
            ]
        ]
    )


def review_deck_keyboard(decks: list[tuple[int | None, str]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for deck_id, label in decks:
        token = "0" if deck_id is None else str(deck_id)
        rows.append([InlineKeyboardButton(text=label, callback_data=f"revdeck:{token}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def edit_card_deck_keyboard(card_id: int, decks: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text=NO_DECK_LABEL, callback_data=f"setdeck:{card_id}:0")]
    ]
    for deck_id, name in decks:
        rows.append(
            [
                InlineKeyboardButton(
                    text=name,
                    callback_data=f"setdeck:{card_id}:{deck_id}",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- КЛАВИАТУРЫ ГЛАВНОГО МЕНЮ И НАВИГАЦИИ ---
def main_menu_kb(*, can_review: bool = True) -> InlineKeyboardMarkup:
    """Клавиатура главного меню: кнопка повторения есть, только когда есть что повторять"""
    rows = [
        [InlineKeyboardButton(text="Колоды", callback_data="menu_decks")],
        [InlineKeyboardButton(text="Статистика", callback_data="menu_stats")],
        [InlineKeyboardButton(text="⭐ Pro", callback_data="menu_pro")],
        [InlineKeyboardButton(text="Настройки", callback_data="settings")],
    ]
    if can_review:
        rows.insert(0, [InlineKeyboardButton(text="▶️ Начать повторение", callback_data="revall")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def pro_menu_kb(invoice_link: str | None = None, price: int = 0) -> InlineKeyboardMarkup:
    """Клавиатура экрана Pro; кнопка оплаты есть, только если подписку можно оформить"""
    rows = [[InlineKeyboardButton(text="◀️ Назад в главное меню", callback_data="back_to_main")]]
    if invoice_link is not None:
        rows.insert(0, [InlineKeyboardButton(text=f"Оформить за {price} ⭐", url=invoice_link)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def decks_menu_kb() -> InlineKeyboardMarkup:
    """Клавиатура меню колод"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="▶️ Повторить колоду", callback_data="menu_review")],
            [InlineKeyboardButton(text="Мои колоды", callback_data="decks_list")],
            [InlineKeyboardButton(text="Добавить колоду", callback_data="deck_add")],
            [InlineKeyboardButton(text="Удалить колоду", callback_data="deck_delete")],
            [InlineKeyboardButton(text="Сменить колоду карточки", callback_data="deck_edit_card")],
            [InlineKeyboardButton(text="Экспортировать колоду", callback_data="deck_export")],
            [InlineKeyboardButton(text="◀️ Назад в главное меню", callback_data="back_to_main")],
        ]
    )


def back_to_decks_kb() -> InlineKeyboardMarkup:
    """Клавиатура возврата в меню колод"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад к колодам", callback_data="menu_decks")]
        ]
    )


def back_to_main_kb() -> InlineKeyboardMarkup:
    """Клавиатура возврата в главное меню"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад в главное меню", callback_data="back_to_main")]
        ]
    )


# --- КЛАВИАТУРЫ ОНБОРДИНГА ---
def onboarding_start_kb() -> InlineKeyboardMarkup:
    """Клавиатура старта онбординга"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Начать настройку", callback_data="onboarding_start")],
            [InlineKeyboardButton(text="✅ Я уже всё установил", callback_data="onboarding_skip")],
        ]
    )


def onboarding_token_kb(token: str) -> InlineKeyboardMarkup:
    """Клавиатура шага с токеном — кнопка копирования через CopyTextButton"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📋 Скопировать токен", copy_text=CopyTextButton(text=token)
                )
            ],
            [
                InlineKeyboardButton(
                    text="➡️ Как создавать карточки", callback_data="onboarding_card"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🏠 Пропустить в главное меню", callback_data="onboarding_finish"
                )
            ],
        ]
    )


def onboarding_token_exists_kb() -> InlineKeyboardMarkup:
    """Клавиатура шага с токеном, когда токен уже выдан"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➡️ Как создавать карточки", callback_data="onboarding_card"
                )
            ],
            [InlineKeyboardButton(text="🔑 Получить новый токен", callback_data="menu_token")],
            [
                InlineKeyboardButton(
                    text="🏠 Пропустить в главное меню", callback_data="onboarding_finish"
                )
            ],
        ]
    )


def onboarding_install_kb() -> InlineKeyboardMarkup:
    """Клавиатура шага установки плагина — только https ссылки"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📦 Репозиторий плагина",
                    url="https://github.com/matveyadamey/Spaced-Repetition-Sync",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❓ Как установить BRAT", callback_data="onboarding_install_brat"
                )
            ],
            [InlineKeyboardButton(text="➡️ Получить токен", callback_data="onboarding_token")],
            [
                InlineKeyboardButton(
                    text="🏠 Пропустить в главное меню", callback_data="onboarding_finish"
                )
            ],
        ]
    )


def onboarding_install_brat_kb() -> InlineKeyboardMarkup:
    """Клавиатура инструкции по установке BRAT"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📦 Репозиторий BRAT", url="https://github.com/TfTHacker/obsidian42-brat"
                )
            ],
            [
                InlineKeyboardButton(
                    text="◀️ Назад к установке плагина", callback_data="onboarding_install"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🏠 Пропустить в главное меню", callback_data="onboarding_finish"
                )
            ],
        ]
    )


def onboarding_card_kb() -> InlineKeyboardMarkup:
    """Клавиатура шага создания карточки"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Готово, начнём!", callback_data="onboarding_finish")],
            [
                InlineKeyboardButton(
                    text="🏠 Пропустить в главное меню", callback_data="onboarding_finish"
                )
            ],
        ]
    )


# --- КЛАВИАТУРЫ ЧАСОВОГО ПОЯСА ---
COMMON_TIMEZONES = (
    ("Калининград", "Europe/Kaliningrad"),
    ("Москва", "Europe/Moscow"),
    ("Самара", "Europe/Samara"),
    ("Екатеринбург", "Asia/Yekaterinburg"),
    ("Омск", "Asia/Omsk"),
    ("Красноярск", "Asia/Krasnoyarsk"),
    ("Иркутск", "Asia/Irkutsk"),
    ("Якутск", "Asia/Yakutsk"),
    ("Владивосток", "Asia/Vladivostok"),
    ("Магадан", "Asia/Magadan"),
    ("Камчатка", "Asia/Kamchatka"),
    ("Минск", "Europe/Minsk"),
    ("Киев", "Europe/Kyiv"),
    ("Алматы", "Asia/Almaty"),
    ("Берлин", "Europe/Berlin"),
    ("Лондон", "Europe/London"),
)


def timezone_kb() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(
            text=f"{label} ({utc_offset_label(timezone)})", callback_data=f"tz:{timezone}"
        )
        for label, timezone in COMMON_TIMEZONES
    ]
    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    rows.append([InlineKeyboardButton(text="Другой пояс", callback_data="tz_other")])
    rows.append([InlineKeyboardButton(text="◀️ Назад к настройкам", callback_data="settings")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_to_settings_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад к настройкам", callback_data="settings")]
        ]
    )


# --- КЛАВИАТУРЫ ТОКЕНА ---
def token_confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Да, выпустить новый", callback_data="token:confirm")],
            [InlineKeyboardButton(text="Отмена", callback_data="back_to_main")],
        ]
    )


def token_keyboard(token: str, back_callback: str = "back_to_main") -> InlineKeyboardMarkup:
    """Универсальная клавиатура для отображения токена с кнопкой копирования"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📋 Скопировать токен", copy_text=CopyTextButton(text=token)
                )
            ],
            [InlineKeyboardButton(text="◀️ Назад", callback_data=back_callback)],
        ]
    )


# --- КЛАВИАТУРЫ УВЕДОМЛЕНИЙ ---
def first_sync_notification_kb() -> InlineKeyboardMarkup:
    """Клавиатура поздравления после первого sync"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="▶️ Начать повторение", callback_data="menu_review")],
            [InlineKeyboardButton(text="🏠 В главное меню", callback_data="back_to_main")],
        ]
    )
