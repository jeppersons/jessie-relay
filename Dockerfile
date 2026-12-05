FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py brain.py tools.py phonemsg.py sweep.py outbound.py texting.py optins.json TWIN_SOUL.md TWIN_BRAIN.md ./
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-8080}"]
