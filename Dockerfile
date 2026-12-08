FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1

COPY ste-lint.py /ste-lint.py
COPY entrypoint.py /entrypoint.py

ENTRYPOINT ["python3", "/entrypoint.py"]
