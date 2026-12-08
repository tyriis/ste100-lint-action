FROM python:3.12-slim

COPY ste-lint.py /ste-lint.py
COPY entrypoint.py /entrypoint.py

ENTRYPOINT ["python3", "/entrypoint.py"]
