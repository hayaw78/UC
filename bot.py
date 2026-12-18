import os
import re
import sqlite3
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
ADMINS = {
    int(x.strip())
    for x in os.environ.get("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
}
SUPPLIER_ID = int(os.environ.get("SUPPLIER_ID", "0").strip() or "0")
MERCHANT_ID = int(os.environ.get("MERCHANT_ID", "0").strip() or "0")
CANCEL_CHAT_ID = int(os.environ.get("CANCEL_CHAT_ID", "0").strip() or "0")

PUBG_PHOTO_URL = os.environ.get("PUBG_PHOTO_URL", "").strip()
P300_PHOTO_URL = os.environ.get("P300_PHOTO_URL", "").strip()
CANCEL_PHOTO_URL = os.environ.get("CANCEL_PHOTO_URL", "").strip()

DB_PATH = os.environ.get("DB_PATH", "uc_bot.db")
conn = sqlite3.connect(DB_PATH, check_same_thread=False)
cur = conn.cursor()
cur.execute("""
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER,
    message_id INTEGER,
    player_id TEXT,
    uc TEXT,
    status TEXT DEFAULT 'open',
    claimed_by TEXT DEFAULT '',
    note TEXT DEFAULT ''
)
""")
conn.commit()


def is_admin(user_id: int) -> bool:
    return bool(ADMINS) and user_id in ADMINS


def format_bubble(order_id: int, player_id: str, uc: str, status: str, claimed_by: str, note: str = "") -> str:
    badge = {
        "open": "🟢 متاح للاستلام",
        "claimed": f"🟠 مستلم بواسطة {claimed_by}",
        "done": f"✅ مكتمل بواسطة {claimed_by}",
        "p300": "⚠️ P300 — يوجد خلل في الطلب",
        "cancelled": "🔴 ملغي (عدم مقدرة المورد على الشحن) — متاح للاستلام",
    }.get(status, status)

    text = (
        f"🧾 *طلب #{order_id}*\n"
        f"━━━━━━━━━━━━━━\n"
        f"🆔 *الـ ID:* `{player_id}`\n"
        f"💎 *الشدات:* `{uc}`\n"
        f"📌 *الحالة:* {badge}"
    )
    if note:
        text += f"\n📝 *ملاحظة:* {note}"
    return text


def order_keyboard(order_id: int, status: str) -> InlineKeyboardMarkup:
    rows = []
    if status in ("open", "cancelled"):
        rows.append([InlineKeyboardButton("✋ استلام الطلب", callback_data=f"claim:{order_id}")])
    if status != "done":
        rows.append([InlineKeyboardButton("✅ تم الشحن", callback_data=f"done:{order_id}")])
        rows.append([
            InlineKeyboardButton("⚠️ P300 (خلل بالطلب)", callback_data=f"p300:{order_id}"),
            InlineKeyboardButton("🔴 إلغاء (غير قادر)", callback_data=f"cancel:{order_id}"),
        ])
    return InlineKeyboardMarkup(rows)


async def send_status_photo(context: ContextTypes.DEFAULT_TYPE, chat_id: int, photo_url: str, caption: str):
    if not photo_url or not chat_id:
        return
    try:
        await context.bot.send_photo(
            chat_id=chat_id,
            photo=photo_url,
            caption=caption,
            parse_mode="Markdown",
        )
    except Exception:
        pass


async def notify_parties(context: ContextTypes.DEFAULT_TYPE, text: str, photo_url: str = ""):
    for target in (SUPPLIER_ID, MERCHANT_ID, CANCEL_CHAT_ID):
        if not target:
            continue
        if photo_url:
            await send_status_photo(context, target, photo_url, text)
        else:
            try:
                await context.bot.send_message(chat_id=target, text=text, parse_mode="Markdown")
            except Exception:
                pass


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await update.message.reply_text(
        "✨ *نظام إدارة طلبات UC*\n"
        "• لإنشاء طلب بالكروب اكتب: `5123456789 60`\n"
        "• بالرد على أي طلب:\n"
        "  - `P300` = يوجد خلل في الطلب\n"
        "  - `الغاء` = عدم مقدرة المورد (يتاح لغيره)\n"
        "  - `تم` أو `Ok` = تأكيد الشحن",
        parse_mode="Markdown",
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg or not msg.text:
        return
    text = msg.text.strip()
    user = msg.from_user
    actor = f"@{user.username}" if user and user.username else (user.first_name if user else "مستخدم")

    if msg.reply_to_message:
        cur.execute(
            "SELECT id, player_id, uc, status, claimed_by FROM orders WHERE chat_id=? AND message_id=?",
            (msg.chat_id, msg.reply_to_message.message_id),
        )
        row = cur.fetchone()
        if row:
            order_id, player_id, uc, status, claimed_by = row
            photo_to_send = ""

            if re.fullmatch(r"p300", text, re.IGNORECASE):
                new_status, new_claimed, note = "p300", claimed_by, f"بواسطة {actor}"
                photo_to_send = P300_PHOTO_URL
                notify_text = (
                    f"⚠️ *تنبيه خلل (P300) — طلب #{order_id}*\n"
                    f"🆔 ID: `{player_id}` | 💎 `{uc}`\n"
                    f"المُبلّغ: {actor}\n"
                    f"السبب: يوجد خلل في الطلب."
                )
            elif re.fullmatch(r"(الغاء|إلغاء|cancel)", text, re.IGNORECASE):
                new_status, new_claimed, note = "cancelled", "", f"أُلغي بواسطة {actor}"
                photo_to_send = CANCEL_PHOTO_URL
                notify_text = (
                    f"🔴 *إلغاء طلب #{order_id} (عدم مقدرة المورد)*\n"
                    f"🆔 ID: `{player_id}` | 💎 `{uc}`\n"
                    f"المورد: {actor}\n"
                    f"الحالة: أُعيد فتح الطلب لاستلام مورد آخر."
                )
            elif re.fullmatch(r"(ok|تم)", text, re.IGNORECASE):
                new_status, new_claimed, note = "done", actor, ""
                notify_text = (
                    f"✅ *تم شحن طلب #{order_id}*\n"
                    f"🆔 ID: `{player_id}` | 💎 `{uc}`\n"
                    f"المنفّذ: {actor}"
                )
            else:
                return

            cur.execute(
                "UPDATE orders SET status=?, claimed_by=?, note=? WHERE id=?",
                (new_status, new_claimed, note, order_id),
            )
            conn.commit()
            try:
                await context.bot.edit_message_text(
                    chat_id=msg.chat_id,
                    message_id=msg.reply_to_message.message_id,
                    text=format_bubble(order_id, player_id, uc, new_status, new_claimed, note),
                    parse_mode="Markdown",
                    reply_markup=order_keyboard(order_id, new_status),
                )
            except Exception:
                pass
            await notify_parties(context, notify_text, photo_to_send)
        return

    m = re.search(r"(\d{7,12})\D+(\d{2,5})", text)
    if not m:
        return
    player_id, uc = m.group(1), f"{m.group(2)} UC"

    cur.execute(
        "INSERT INTO orders (chat_id, message_id, player_id, uc, status) VALUES (?, 0, ?, ?, 'open')",
        (msg.chat_id, player_id, uc),
    )
    order_id = cur.lastrowid
    conn.commit()

    bubble = await msg.reply_text(
        format_bubble(order_id, player_id, uc, "open", ""),
        parse_mode="Markdown",
        reply_markup=order_keyboard(order_id, "open"),
    )
    cur.execute("UPDATE orders SET message_id=? WHERE id=?", (bubble.message_id, order_id))
    conn.commit()

    await send_status_photo(
        context,
        msg.chat_id,
        PUBG_PHOTO_URL,
        f"🎮 *طلب ببجي #{order_id}* — ID: `{player_id}` | 💎 `{uc}`",
    )
    await notify_parties(
        context,
        f"🆕 *طلب جديد #{order_id}*\n🆔 ID: `{player_id}` | 💎 `{uc}`",
        PUBG_PHOTO_URL,
    )


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q or not q.data:
        return

    action, raw_id = q.data.split(":", 1)
    order_id = int(raw_id)
    cur.execute(
        "SELECT chat_id, message_id, player_id, uc, status, claimed_by FROM orders WHERE id=?",
        (order_id,),
    )
    row = cur.fetchone()
    if not row:
        await q.answer("الطلب غير موجود.", show_alert=True)
        return

    chat_id, message_id, player_id, uc, status, claimed_by = row
    actor = f"@{q.from_user.username}" if q.from_user and q.from_user.username else (q.from_user.first_name if q.from_user else "مستخدم")
    user_id = q.from_user.id if q.from_user else 0
    note = ""
    notify_text = ""
    photo_to_send = ""

    if action == "claim":
        if status == "claimed" and claimed_by and claimed_by != actor and not is_admin(user_id):
            await q.answer("هذا الطلب مستلم مسبقاً.", show_alert=True)
            return
        status, claimed_by, note = "claimed", actor, ""
        await q.answer("تم استلام الطلب ✅")
    elif action == "done":
        if not is_admin(user_id) and claimed_by and claimed_by != actor:
            await q.answer("التأكيد للمستلم أو الأدمن فقط.", show_alert=True)
            return
        status, claimed_by, note = "done", actor, ""
        notify_text = f"✅ *تم شحن طلب #{order_id}*\n🆔 ID: `{player_id}` | 💎 `{uc}`\nالمنفّذ: {actor}"
        await q.answer("تم تأكيد الشحن ✅")
    elif action == "p300":
        status, note = "p300", f"بواسطة {actor}"
        photo_to_send = P300_PHOTO_URL
        notify_text = (
            f"⚠️ *تنبيه خلل (P300) — طلب #{order_id}*\n"
            f"🆔 ID: `{player_id}` | 💎 `{uc}`\n"
            f"المُبلّغ: {actor}\n"
            f"السبب: يوجد خلل في الطلب."
        )
        await q.answer("تم تسجيل خلل P300 ⚠️")
    elif action == "cancel":
        status, claimed_by, note = "cancelled", "", f"أُلغي بواسطة {actor}"
        photo_to_send = CANCEL_PHOTO_URL
        notify_text = (
            f"🔴 *إلغاء طلب #{order_id} (عدم مقدرة المورد)*\n"
            f"🆔 ID: `{player_id}` | 💎 `{uc}`\n"
            f"المورد: {actor}\n"
            f"الحالة: أُعيد فتح الطلب لاستلام مورد آخر."
        )
        await q.answer("تم الإلغاء وإتاحة الطلب لمورد آخر 🔴")
    else:
        await q.answer()
        return

    cur.execute(
        "UPDATE orders SET status=?, claimed_by=?, note=? WHERE id=?",
        (status, claimed_by, note, order_id),
    )
    conn.commit()

    if notify_text:
        await notify_parties(context, notify_text, photo_to_send)

    try:
        await q.edit_message_text(
            format_bubble(order_id, player_id, uc, status, claimed_by, note),
            parse_mode="Markdown",
            reply_markup=order_keyboard(order_id, status),
        )
    except Exception:
        pass


def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN is missing.")
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.run_polling()


if __name__ == "__main__":
    main()
