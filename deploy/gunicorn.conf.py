"""Production WSGI settings for the single t3.micro instance."""

wsgi_app = "foodcat.gateway:create_app()"
bind = "0.0.0.0:80"  # nosec B104 - this is the existing public EC2 listener
workers = 1
worker_class = "gthread"
threads = 4
worker_connections = 64
backlog = 64
timeout = 120  # Worker heartbeat, independent of request duration.
graceful_timeout = 150
keepalive = 2
control_socket_disable = True
forwarded_allow_ips = ""
raw_env = [
    "OMP_NUM_THREADS=1",
    "OMP_THREAD_LIMIT=1",
    "OPENBLAS_NUM_THREADS=1",
    "MKL_NUM_THREADS=1",
    "FOODCAT_SHAP_INTERVAL_SECONDS=90",
]


def post_worker_init(worker):
    # Load and check the four artifacts before the worker starts serving requests.
    # Only the application worker loads the models, so the master stays small.
    from foodcat import inference, lime_explanation, shap_explanation  # noqa: F401
