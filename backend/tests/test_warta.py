import asyncio

from services import push_notif, telegram_notify, warta


def _jalankan(monkeypatch, email_ok, telegram_ok, aktif, push=0, push_aktif=False):
    async def email(subjek, teks, url="/"):
        return email_ok

    async def kirim_push(subjek, teks, url):
        return push

    async def telegram(teks, parse_mode="Markdown"):
        return telegram_ok

    monkeypatch.setattr(warta, "kirim_email", email)
    monkeypatch.setattr(warta, "kirim_push", kirim_push)
    monkeypatch.setattr(warta, "email_aktif", lambda: aktif)
    monkeypatch.setattr(push_notif, "aktif", lambda: push_aktif)
    monkeypatch.setattr(telegram_notify, "send_telegram_message", telegram)
    return asyncio.run(warta.peringatan("Uji", "isi"))


def test_unread_telegram_never_counts_as_delivered_once_email_is_set_up(monkeypatch):
    assert _jalankan(monkeypatch, email_ok=False, telegram_ok=True, aktif=True) is False
    assert _jalankan(monkeypatch, email_ok=True, telegram_ok=False, aktif=True) is True


def test_telegram_still_counts_before_email_is_set_up(monkeypatch):
    assert _jalankan(monkeypatch, email_ok=False, telegram_ok=True, aktif=False) is True


def test_email_off_without_key(monkeypatch):
    monkeypatch.setattr(warta.settings, "RESEND_API_KEY", "")
    assert asyncio.run(warta.kirim_email("x", "y")) is False


def test_push_alone_counts_as_delivered(monkeypatch):
    assert _jalankan(monkeypatch, email_ok=False, telegram_ok=False, aktif=True, push=1, push_aktif=True) is True
    assert _jalankan(monkeypatch, email_ok=False, telegram_ok=True, aktif=False, push=0, push_aktif=True) is False


def test_push_text_is_one_short_line():
    assert warta.ringkas("Baris satu\n\n- dua\n") == "Baris satu - dua"
    assert len(warta.ringkas("x" * 500)) == 180


def test_news_skips_email(monkeypatch):
    async def email(subjek, teks, url="/"):
        raise AssertionError("daily news must not send email")

    async def kirim_push(subjek, teks, url):
        return 1

    async def telegram(teks, parse_mode="Markdown"):
        return False

    monkeypatch.setattr(warta, "kirim_email", email)
    monkeypatch.setattr(warta, "kirim_push", kirim_push)
    monkeypatch.setattr(push_notif, "aktif", lambda: True)
    monkeypatch.setattr(telegram_notify, "send_telegram_message", telegram)
    assert asyncio.run(warta.kabar("Agenda", "isi")) is True
