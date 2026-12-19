# core/autopilot/notifiers.py
import json
import html
import urllib.request
from utils.config import cfg
from utils.helpers import write_error_log


def send_telegram(text_html):
    token = cfg.get('TG_Bot_Token', '').strip()
    chat_id = cfg.get('TG_Chat_ID', '').strip()
    if not token or not chat_id:
        return False, "Не задан токен или Chat ID"

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({
        'chat_id': chat_id,
        'text': text_html,
        'parse_mode': 'HTML',
        'disable_web_page_preview': True
    }).encode('utf-8')
    req = urllib.request.Request(url, data=payload, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return resp.getcode() == 200, "Telegram: OK"
    except urllib.error.URLError as e:
        write_log("system", f"Telegram: сетевая ошибка ({e.reason})")
        return False, f"Telegram: {e.reason}"
    except Exception as e:
        write_error_log("Telegram send error", e)
        return False, f"Telegram: {e}"


def send_discord(text_md):
    webhook = cfg.get('Discord_Webhook', '').strip()
    if not webhook:
        return False, "Не задан Discord Webhook"

    payload = json.dumps({'content': text_md[:1900]}).encode('utf-8')
    req = urllib.request.Request(
        webhook,
        data=payload,
        headers={'Content-Type': 'application/json', 'User-Agent': 'tbr-pro/4.1'}
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return resp.getcode() in (200, 204), "Discord: OK"
    except urllib.error.URLError as e:
        write_log("system", f"Discord: сетевая ошибка ({e.reason})")
        return False, f"Discord: {e.reason}"
    except Exception as e:
        write_error_log("Discord send error", e)
        return False, f"Discord: {e}"


def _deliver_direct_checked(title, lines, critical=False):
    try:
        from core.autopilot.webhooks_bundler import emit_webhook
        emit_webhook('alert' if critical else 'notification', {'title': title, 'lines': list(lines or []), 'critical': critical})
    except Exception:
        pass
    try:
        from core.ops.lineage_notes_events import push_activity
        push_activity('alert' if critical else 'notify', title)
    except Exception:
        pass

    tg_msg = f"<b>{html.escape(title)}</b>\n" + "\n".join(html.escape(l) for l in lines)
    dc_msg = f"**{title}**\n" + "\n".join(lines)
    results = []
    any_ok = False
    if cfg.get('TG_Bot_Token', '').strip() and cfg.get('TG_Chat_ID', '').strip():
        ok_tg, res_tg = send_telegram(tg_msg)
        results.append(res_tg)
        any_ok = any_ok or ok_tg
    if cfg.get('Discord_Webhook', '').strip():
        ok_dc, res_dc = send_discord(dc_msg)
        results.append(res_dc)
        any_ok = any_ok or ok_dc
    return any_ok, results


def _deliver_direct(title, lines, critical=False):
    _, results = _deliver_direct_checked(title, lines, critical=critical)
    return results


def notify_all_checked(title, lines, critical=False, bundle=False):
    if not critical:
        try:
            from core.autopilot.dnd_digest import is_dnd_active_now, queue_dnd_message
            if is_dnd_active_now():
                queue_dnd_message(title, lines)
                return {'ok': False, 'dnd_deferred': True, 'bundled': False, 'results': ["DND: отложено в тихий час"]}
        except Exception:
            pass
        if bundle or cfg.getboolean('Alert_Bundler_Enabled', True):
            try:
                from core.autopilot.webhooks_bundler import queue_bundled_alert
                queue_bundled_alert(title, lines, lambda t, l: _deliver_direct(t, l, critical=False))
                return {'ok': True, 'dnd_deferred': False, 'bundled': True, 'results': ["Bundled (45s)"]}
            except Exception:
                pass

    any_ok, results = _deliver_direct_checked(title, lines, critical=critical)
    return {'ok': any_ok, 'dnd_deferred': False, 'bundled': False, 'results': results}


def notify_all(title, lines, critical=False, bundle=False):
    return notify_all_checked(title, lines, critical=critical, bundle=bundle)['results']


def test_notifications():
    has_tg = bool(cfg.get('TG_Bot_Token', '').strip() and cfg.get('TG_Chat_ID', '').strip())
    has_dc = bool(cfg.get('Discord_Webhook', '').strip())
    if not has_tg and not has_dc:
        return False, ["Не настроен ни Telegram, ни Discord."]
    res = notify_all_checked("⚡ tbr PRO — Тест уведомлений", ["Связь настроена! Бот готов присылать отчёты."], critical=True)
    return res['ok'], res['results']
