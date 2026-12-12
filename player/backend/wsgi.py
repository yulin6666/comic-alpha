"""One worker owns the persistent filesystem and recovers interrupted jobs once."""
import fcntl
from app import app as application
from paths import data_root
from tenancy import hosted

_lock = None
if hosted():
    root=data_root();root.mkdir(parents=True,exist_ok=True)
    _lock=(root/'.player-worker.lock').open('a')
    try:
        fcntl.flock(_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError('This data volume already has a Player worker. Use one worker and one replica.') from None

from generation import recover_jobs
recover_jobs()
