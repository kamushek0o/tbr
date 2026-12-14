# utils/config.py
import os
import sys
import shutil
import configparser
from utils.helpers import APP_DATA_DIR

if getattr(sys, 'frozen', False):
    OLD_BASE_DIR = os.path.dirname(sys.executable)
else:
    OLD_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CONFIG_FILE = os.path.join(APP_DATA_DIR, 'config.ini')
OLD_CONFIG_FILE = os.path.join(OLD_BASE_DIR, 'config.ini')


class AppConfig:
    def __init__(self):
        self.config_file = CONFIG_FILE
        self.config = configparser.ConfigParser()
        self._migrate_old_config()
        self.load()

    def _migrate_old_config(self):
        if not os.path.exists(self.config_file) and os.path.exists(OLD_CONFIG_FILE):
            try:
                os.makedirs(APP_DATA_DIR, exist_ok=True)
                shutil.move(OLD_CONFIG_FILE, self.config_file)
            except Exception:
                try:
                    shutil.copy2(OLD_CONFIG_FILE, self.config_file)
                except Exception:
                    pass

    def load(self):
        self.config.clear()
        if os.path.exists(self.config_file):
            try:
                self.config.read(self.config_file, encoding='utf-8')
            except Exception:
                pass
        if 'Settings' not in self.config:
            self.config['Settings'] = {}

        defaults = {
            'Theme': 'True',
            'Web_Port': '5000',
            'Web_Host': '127.0.0.1',
            'Web_Password': '',
            'AutoStartWeb': 'True',
            'AutoOpenBrowser': 'False',
            'WebUI_Address': '',
            'WebUI_Port': '',
            'WebUI_User': 'admin',
            'WebUI_Password': '',
            'Weight_W1': '70',
            'Weight_W2': '30',
            'Weight_W3': '0',
            'Snapshot_Interval_Min': '60',
            'Start_Minimized': 'False',
            'Auto_Enabled': 'False',
            'Auto_Interval_Min': '5',
            'TG_Bot_Token': '',
            'TG_Chat_ID': '',
            'Discord_Webhook': '',
            'Alert_Disk_Min_GiB': '0',
            'Alert_QB_Down': 'False',
            'KeepAwake_Enabled': 'False',
            'KeepAwake_Min_KB': '500',
            'KeepAwake_Display': 'False',
            'AutoRecheck_Enabled': 'False',
            'Watchdog_Enabled': 'False',
            'Watchdog_Timeout_Min': '3',
            'Watchdog_Exe_Path': '',
            'Manifest_Weekly': 'False',
            'Manifest_Last_Run': '0',
            'Autopilot_Frozen_Until': '0',
            'Vault_Aggregate_Mode': 'exclude',
            'DND_Enabled': 'False',
            'DND_Start': '23:00',
            'DND_End': '08:00',
            'DND_Days': '0,1,2,3,4,5,6',
            'Digest_Mode': 'off',
            'Digest_Hour': '21',
            'Digest_Weekday': '6',
            'Digest_Last_Sent_Ts': '0',
            'Snooze_Saved_DL': '0',
            'Snooze_Saved_UP': '0',
            'Max_Channel_Mbps': '1000',
            'RAM_Metric_Mode': 'available'
        }
        changed = False
        for k, v in defaults.items():
            if k not in self.config['Settings']:
                self.config['Settings'][k] = v
                changed = True
        if changed or not os.path.exists(self.config_file):
            self.save()

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.config_file), exist_ok=True)
            with open(self.config_file, 'w', encoding='utf-8') as f:
                self.config.write(f)
        except Exception:
            pass

    def get(self, key, fallback=''):
        return self.config.get('Settings', key, fallback=fallback)

    def getint(self, key, fallback=0):
        try:
            val = self.config.get('Settings', key, fallback='').strip()
            return int(val) if val else fallback
        except (ValueError, TypeError):
            return fallback

    def getboolean(self, key, fallback=False):
        try:
            return self.config.getboolean('Settings', key, fallback=fallback)
        except (ValueError, TypeError):
            return fallback

    def set(self, key, value):
        if 'Settings' not in self.config:
            self.config['Settings'] = {}
        self.config['Settings'][key] = str(value)


cfg = AppConfig()