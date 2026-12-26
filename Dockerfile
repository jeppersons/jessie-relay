FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY tac_app.py brain.py notebook.py acronyms.py tools.py phonemsg.py sweep.py outbound.py texting.py callog.py optins.json TWIN_SOUL.md TWIN_BRAIN.md ./
COPY knowledge ./knowledge
CMD ["python3", "tac_app.py"]
