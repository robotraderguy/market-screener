# Railway reads this. `--host 0.0.0.0` because a container binding loopback
# answers only itself, and the symptom is a health check that times out rather
# than an error naming the cause. $PORT is assigned per deploy and must never
# be hardcoded. No gunicorn: that is a WSGI server and this app is ASGI.
web: uvicorn app.web:app --host 0.0.0.0 --port $PORT
