import os
from pathlib import Path

if os.getenv('PANELPLAY_DATA_DIR'):
    os.environ['PANELPLAY_DATA_DIR']=str(Path(os.environ['PANELPLAY_DATA_DIR']).expanduser().resolve())
chdir=str(Path(__file__).resolve().parent/'backend')
bind='0.0.0.0:'+os.getenv('PORT','8102')
workers=1
worker_class='gthread'
threads=8
timeout=120
graceful_timeout=660
keepalive=5
accesslog='-'
errorlog='-'
capture_output=True
preload_app=False
