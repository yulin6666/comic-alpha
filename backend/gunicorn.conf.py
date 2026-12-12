import os
bind = "0.0.0.0:" + os.environ.get("PORT", "8080")
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
worker_class = "gthread"
threads = 4
timeout = 60
graceful_timeout = 30
accesslog = "-"
errorlog = "-"
loglevel = "info"
# Omit query strings, cookies, tokens and bodies.
access_log_format = '%({x-railway-request-id}i)s %(m)s %(U)s %(s)s %(L)s'
forwarded_allow_ips = ""
