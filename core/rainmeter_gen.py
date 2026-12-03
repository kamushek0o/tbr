# core/rainmeter_gen.py
import os
import io
import json
import struct
import zipfile
from copy import deepcopy
from utils.config import cfg
from core.version import get_app_version
from core.rainmeter_env import (
    get_rainmeter_skins_dir, find_rainmeter_exe, refresh_rainmeter_cli
)
from core.rainmeter_fonts import collect_font_bytes, ensure_skin_fonts
from core.rainmeter_templates import (
    build_header_block, build_speed_hist_block, build_bars_24h_block,
    build_gauges_block, build_tuner_block, build_topn_block
)

DEFAULT_BLOCK_ORDER = ['header', 'speed_hist', 'bars_24h', 'gauges', 'tuner', 'top_n']

DEFAULT_RM_CONFIG = {
    'layout': 'radar',
    'columns': 1,
    'skin_width': 350,
    'speed_unit': 'mib',       # mib | mbs | mbps
    'speed_precision': 2,      # 0 | 1 | 2
    'scale_24h': 'lin',        # lin | log10
    'scale_top': 'lin',        # lin | log10
    'top_n': 5,                # 3..10
    'show_other': True,
    'show_speed': True,
    'show_graph': True,
    'show_24h_bars': True,
    'show_channel_bar': True,
    'show_disk': True,
    'show_qb_status': True,
    'show_tuner': True,
    'show_top5': True,
    'top_group_by': 'torrents', # torrents | trackers | tags
    'top_period': 'all',        # all | 1d | 7d | 30d
    'block_order': DEFAULT_BLOCK_ORDER,
    'graph_mode': 'up_dl',
    'graph_height': 56,
    'graph_24h_height': 40,
    'bar_thickness': 5,
    'top_bar_thickness': 3,
    'graph_up_color': '#2ECC71',
    'graph_dl_color': '#3498DB',
    'graph_24h_color': '#9B59B6',
    'channel_bar_color': '#2ECC71',
    'disk_bar_color': '#E67E22',
    'top_bar_color': '#F39C12',
    'graph_opacity': 75,
    'graph_grid': True,
    'disk_warn_gb': 20,
    'theme_mode': 'custom',
    'bg_color': '#1A1A20',
    'bg_gradient': False,
    'bg_color2': '#0D0D12',
    'bg_angle': 180,
    'text_color': '#FFFFFF',
    'accent_color': '#2ECC71',
    'border_color': '#FFFFFF',
    'border_opacity': 18,
    'border_width': 1,
    'bg_opacity': 88,
    'frosted_glass': True,
    'border_radius': 12,
    'padding': 12,
    'font_name': 'Segoe UI',
    'font_title_size': 12,
    'font_val_size': 11,
    'font_small_size': 9,
    'poll_sec': 2,
    'server_url': ''
}


def get_saved_rm_config():
    res = deepcopy(DEFAULT_RM_CONFIG)
    raw = cfg.get('Rainmeter_Config_JSON', '').strip()
    if raw:
        try:
            d = json.loads(raw)
            if isinstance(d, dict):
                res.update(d)
        except Exception:
            pass
    return res


def save_rm_config(patch):
    cur = get_saved_rm_config()
    if isinstance(patch, dict):
        for k in DEFAULT_RM_CONFIG:
            if k in patch:
                cur[k] = patch[k]
    cur['columns'] = 2 if cur.get('columns') == 2 else 1
    cur['skin_width'] = max(240, min(650, int(cur.get('skin_width', 350) or 350)))
    cur['top_n'] = max(3, min(10, int(cur.get('top_n', 5) or 5)))
    cur['speed_precision'] = max(0, min(2, int(cur.get('speed_precision', 2) or 2)))
    cur['bg_opacity'] = max(0, min(100, int(cur.get('bg_opacity', 88) or 0)))
    cur['border_opacity'] = max(0, min(100, int(cur.get('border_opacity', 18) or 0)))
    cur['border_width'] = max(0, min(4, int(cur.get('border_width', 1) or 0)))
    cur['border_radius'] = max(0, min(30, int(cur.get('border_radius', 12) or 0)))
    cur['padding'] = max(4, min(32, int(cur.get('padding', 12) or 12)))
    cur['font_title_size'] = max(9, min(22, int(cur.get('font_title_size', 12) or 12)))
    cur['font_val_size'] = max(9, min(20, int(cur.get('font_val_size', 11) or 11)))
    cur['font_small_size'] = max(7, min(16, int(cur.get('font_small_size', 9) or 9)))
    cur['poll_sec'] = max(1, min(10, int(cur.get('poll_sec', 2) or 2)))
    if cur.get('top_period') not in ('all', '1d', '7d', '30d'):
        cur['top_period'] = 'all'
    if cur.get('top_group_by') not in ('torrents', 'trackers', 'tags'):
        cur['top_group_by'] = 'torrents'
    if not isinstance(cur.get('block_order'), list) or not cur['block_order']:
        cur['block_order'] = list(DEFAULT_BLOCK_ORDER)
    cfg.set('Rainmeter_Config_JSON', json.dumps(cur, ensure_ascii=False))
    cfg.save()
    return cur


def _hex_to_rgb_tuple(hex_col, fallback=(26, 26, 32)):
    h = str(hex_col or '').strip().lstrip('#')
    if len(h) == 6:
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        except ValueError:
            pass
    return fallback


def _rgb_str(tup):
    return f"{tup[0]},{tup[1]},{tup[2]}"


def _normalize_rm_server_url(raw_url):
    u = str(raw_url or '').strip().rstrip('/')
    u = u.replace('://0.0.0.0', '://127.0.0.1').replace('://*', '://127.0.0.1')
    return u or 'http://127.0.0.1:5000'


def generate_rainmeter_ini(rm_cfg, server_url, api_token):
    c = dict(DEFAULT_RM_CONFIG)
    c.update(rm_cfg or {})
    layout = c.get('layout', 'standard')
    w = int(c.get('skin_width', 350))
    pad = int(c.get('padding', 12))
    rad = int(c.get('border_radius', 12))
    cols = 2 if c.get('columns') == 2 else 1

    fs_title = int(c.get('font_title_size', 12))
    fs_val = int(c.get('font_val_size', 11))
    fs_small = int(c.get('font_small_size', 9))

    sp_unit = c.get('speed_unit', 'mib')
    unit_lbl = {'mbps': 'Mbit/s', 'mbs': 'MB/s'}.get(sp_unit, 'MiB/s')
    sp_key = {'mbps': 'mbps', 'mbs': 'mbs'}.get(sp_unit, 'mib')

    bg_alpha = int(round((int(c.get('bg_opacity', 88)) / 100.0) * 255))
    gr_alpha = int(round((int(c.get('graph_opacity', 75)) / 100.0) * 255))
    bdr_alpha = int(round((int(c.get('border_opacity', 18)) / 100.0) * 255))
    bdr_w = int(c.get('border_width', 1))

    cap_mbps = max(10, cfg.getint('Max_Channel_Mbps', 1000))
    cap_def = float(cap_mbps) if sp_unit == 'mbps' else round((cap_mbps * 1_000_000) / 8.0 / (1024 * 1024), 2)

    bg_rgb = _rgb_str(_hex_to_rgb_tuple(c['bg_color'], (26, 26, 32)))
    bg2_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('bg_color2'), (13, 13, 18)))
    txt_rgb = _rgb_str(_hex_to_rgb_tuple(c['text_color'], (255, 255, 255)))
    acc_rgb = _rgb_str(_hex_to_rgb_tuple(c['accent_color'], (46, 204, 113)))
    bdr_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('border_color'), (255, 255, 255)))
    up_t = _hex_to_rgb_tuple(c['graph_up_color'], (46, 204, 113))
    dl_t = _hex_to_rgb_tuple(c['graph_dl_color'], (52, 152, 219))
    both_t = ((up_t[0] + dl_t[0]) // 2, (up_t[1] + dl_t[1]) // 2, (up_t[2] + dl_t[2]) // 2)
    h24_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('graph_24h_color'), (155, 89, 182)))
    chan_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('channel_bar_color'), (46, 204, 113)))
    disk_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('disk_bar_color'), (230, 126, 34)))
    top_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('top_bar_color'), (243, 156, 18)))

    has_qb_st = bool(c.get('show_qb_status', True) and layout != 'compact')
    finish_act = (
        'FinishAction=[!SetOption MeterQbStatus Text "%1 (%2)"][!UpdateMeasureGroup DesktopData][!UpdateMeter *][!Redraw]'
        if has_qb_st else
        'FinishAction=[!UpdateMeasureGroup DesktopData][!UpdateMeter *][!Redraw]'
    )
    err_acts = [
        'OnConnectErrorAction=[!SetOption MeterQbStatus Text "offline (Нет связи с tbr)"][!UpdateMeter MeterQbStatus][!Redraw]',
        'OnDownloadErrorAction=[!SetOption MeterQbStatus Text "offline (Ошибка HTTP tbr)"][!UpdateMeter MeterQbStatus][!Redraw]',
    ] if has_qb_st else []

    body = [
        "", "[Variables]",
        f"ServerURL={_normalize_rm_server_url(server_url)}", f"ApiToken={api_token}",
        f"FontName={c['font_name']}", f"FontSize={fs_val}", f"SkinW={w}", f"Pad={pad}", f"Radius={rad}",
        f"GraphH={int(c.get('graph_height', 56))}",
        f"BgCol={bg_rgb},{bg_alpha}", f"TxtCol={txt_rgb},255", f"MutCol={txt_rgb},155", f"AccCol={acc_rgb},255",
        f"UpGraphCol={_rgb_str(up_t)},{gr_alpha}", f"DlGraphCol={_rgb_str(dl_t)},{gr_alpha}",
        f"BothGraphCol={_rgb_str(both_t)},{min(255, gr_alpha + 25)}",
        f"Bar24hCol={h24_rgb},220", f"ChanBarCol={chan_rgb},240", f"DiskBarCol={disk_rgb},240", f"TopBarCol={top_rgb},220",
        f"BorderCol={bdr_rgb},{bdr_alpha}", f"PollSec={int(c.get('poll_sec', 2))}",
        "", "[MeasureWeb]", "Measure=Plugin", "Plugin=WebParser",
        "URL=#ServerURL#/api/widget/desktop?format=ini&token=#ApiToken#",
        "Header=Authorization: Bearer #ApiToken#",
        "CodePage=65001", "UpdateRate=#PollSec#",
        "RegExp=(?s)(.*)", "StringIndex=1",
        finish_act,
        *err_acts,
        "", "[StyleText]", "FontFace=#FontName#", f"FontSize={fs_val}", "FontColor=#TxtCol#", "AntiAlias=1",
    ]

    block_order = [b for b in c.get('block_order', DEFAULT_BLOCK_ORDER) if b in DEFAULT_BLOCK_ORDER]
    for b in DEFAULT_BLOCK_ORDER:
        if b not in block_order:
            block_order.append(b)

    meters = []
    ver = get_app_version()

    if cols == 1:
        y = pad
        for b_id in block_order:
            if b_id == 'header':
                blk, y = build_header_block(c, layout, w, pad, y, fs_title, fs_small, ver)
            elif b_id == 'speed_hist':
                blk, y = build_speed_hist_block(c, w, pad, y, fs_val, fs_small, cap_def, sp_key, unit_lbl, _rgb_str(up_t), _rgb_str(dl_t))
            elif b_id == 'bars_24h':
                blk, y = build_bars_24h_block(c, w, pad, y, fs_small)
            elif b_id == 'gauges':
                blk, y = build_gauges_block(c, w, pad, y, fs_small, fs_title, cap_mbps)
            elif b_id == 'tuner':
                blk, y = build_tuner_block(c, w, pad, y, fs_small)
            elif b_id == 'top_n':
                blk, y = build_topn_block(c, w, pad, y, fs_small)
            else:
                blk = []
            meters += blk
        skin_h = max(60, y + pad - 4)
    else:
        col_w = (w - pad * 3) // 2
        half = (len(block_order) + 1) // 2
        left_blocks, right_blocks = block_order[:half], block_order[half:]
        y_l, y_r = pad, pad

        for b_id in left_blocks:
            if b_id == 'header':
                blk, y_l = build_header_block(c, layout, pad + col_w, pad, y_l, fs_title, fs_small, ver)
            elif b_id == 'speed_hist':
                blk, y_l = build_speed_hist_block(c, pad + col_w, pad, y_l, fs_val, fs_small, cap_def, sp_key, unit_lbl, _rgb_str(up_t), _rgb_str(dl_t))
            elif b_id == 'bars_24h':
                blk, y_l = build_bars_24h_block(c, pad + col_w, pad, y_l, fs_small)
            elif b_id == 'gauges':
                blk, y_l = build_gauges_block(c, pad + col_w, pad, y_l, fs_small, fs_title, cap_mbps)
            elif b_id == 'tuner':
                blk, y_l = build_tuner_block(c, pad + col_w, pad, y_l, fs_small)
            elif b_id == 'top_n':
                blk, y_l = build_topn_block(c, pad + col_w, pad, y_l, fs_small)
            else:
                blk = []
            meters += blk

        r_pad = pad * 2 + col_w
        for b_id in right_blocks:
            if b_id == 'header':
                blk, y_r = build_header_block(c, layout, w, r_pad, y_r, fs_title, fs_small, ver)
            elif b_id == 'speed_hist':
                blk, y_r = build_speed_hist_block(c, w, r_pad, y_r, fs_val, fs_small, cap_def, sp_key, unit_lbl, _rgb_str(up_t), _rgb_str(dl_t))
            elif b_id == 'bars_24h':
                blk, y_r = build_bars_24h_block(c, w, r_pad, y_r, fs_small)
            elif b_id == 'gauges':
                blk, y_r = build_gauges_block(c, w, r_pad, y_r, fs_small, fs_title, cap_mbps)
            elif b_id == 'tuner':
                blk, y_r = build_tuner_block(c, w, r_pad, y_r, fs_small)
            elif b_id == 'top_n':
                blk, y_r = build_topn_block(c, w, r_pad, y_r, fs_small)
            else:
                blk = []
            meters += blk
        skin_h = max(60, max(y_l, y_r) + pad - 4)

    header = ["[Rainmeter]", "Update=1000", "AccurateText=1", f"SkinWidth={w}", f"SkinHeight={skin_h}"]
    if c.get('frosted_glass'):
        header += ["Blur=1", f"BlurRegion=2,0,0,{w},{skin_h},{rad}"]

    is_bg_grad = bool(c.get('bg_gradient'))
    fill_spec = "Fill LinearGradient MyBgGrad" if is_bg_grad else "Fill Color #BgCol#"
    stroke_spec = f"StrokeWidth {bdr_w} | Stroke Color #BorderCol#" if bdr_w > 0 else "StrokeWidth 0"

    bg_block = [
        "", "[MeterBg]", "Meter=Shape", "X=0", "Y=0",
        f"Shape=Rectangle 1,1,{w - 2},{skin_h - 2},{rad} | {fill_spec} | {stroke_spec}",
    ]
    if is_bg_grad:
        bg_angle = int(c.get('bg_angle', 180) or 180)
        bg_block.append(f"MyBgGrad={bg_angle} | {bg_rgb},{bg_alpha} ; 0.0 | {bg2_rgb},{bg_alpha} ; 1.0")

    return "\r\n".join(header + body + bg_block + meters) + "\r\n"


def install_rainmeter_local(rm_cfg, server_url, api_token):
    if os.name != 'nt':
        return False, 'Локальная установка доступна только на Windows'
    skins_dir = get_rainmeter_skins_dir()
    if not skins_dir:
        return False, 'Папка скинов Rainmeter не найдена'

    skin_dir = os.path.join(skins_dir, 'tbrPRO')
    os.makedirs(os.path.join(skin_dir, '@Resources'), exist_ok=True)
    ensure_skin_fonts(skin_dir, rm_cfg.get('font_name', 'Segoe UI'))

    ini_text = generate_rainmeter_ini(rm_cfg, server_url, api_token)
    ini_path = os.path.join(skin_dir, 'tbrPRO.ini')
    tmp_path = ini_path + '.tmp'
    with open(tmp_path, 'wb') as f:
        f.write(ini_text.encode('utf-8-sig'))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, ini_path)

    rm_exe = find_rainmeter_exe()
    refreshed = refresh_rainmeter_cli(rm_exe)
    msg = f"Скин установлен в {ini_path}" + (" и активирован в Rainmeter!" if refreshed else " (запустите Rainmeter и обновите скины).")
    return True, msg


def build_rmskin_bytes(rm_cfg, server_url, api_token):
    ver = get_app_version()
    rmskin_ini = f"[rmskin]\r\nName=tbrPRO\r\nAuthor=tbr PRO\r\nVersion={ver}\r\nMinimumRainmeter=4.5.0\r\nLoadType=Skin\r\nLoad=tbrPRO\\tbrPRO.ini\r\n"
    ini_text = generate_rainmeter_ini(rm_cfg, server_url, api_token)
    font_fname, font_bytes = collect_font_bytes(rm_cfg.get('font_name', 'Segoe UI'))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('RMSKIN.ini', rmskin_ini.encode('utf-8-sig'))
        zf.writestr('Skins/tbrPRO/tbrPRO.ini', ini_text.encode('utf-8-sig'))
        if font_fname and font_bytes:
            zf.writestr(f'Skins/tbrPRO/@Resources/Fonts/{font_fname}', font_bytes)

    zip_bytes = buf.getvalue()
    footer = struct.pack('<Q', len(zip_bytes)) + b'\x00' + b'RMSKIN\x00'
    return zip_bytes + footer, f"tbrPRO_{ver}.rmskin"
