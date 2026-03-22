import multiprocessing

# Cap at 2 workers — each worker loads 3 YOLO models (~300 MB each) into RAM.
# cpu*2+1 would OOM on an 8 GB server.
workers = min(multiprocessing.cpu_count(), 2)

# gthread required when threads > 1
worker_class = "gthread"
threads = 4

# Bind address — nginx proxies to this
bind = "0.0.0.0:8080"

# Graceful restart timeout
timeout = 120
graceful_timeout = 30
keepalive = 5

# Logging — goes to stdout so Docker/systemd captures it
accesslog = "-"
errorlog = "-"
loglevel = "warning"

# Recycle workers after N requests to prevent memory leaks
max_requests = 1000
max_requests_jitter = 100
