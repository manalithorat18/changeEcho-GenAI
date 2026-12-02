FROM python:3.12-slim
COPY requirements.txt /tmp/changeecho-requirements.txt
RUN python -m pip install --no-cache-dir -r /tmp/changeecho-requirements.txt
