FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends chromium nodejs fonts-dejavu-core ca-certificates && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir playwright==1.55.0 pandas==2.3.2 openpyxl==3.1.5 python-docx==1.2.0 python-pptx==1.0.2 reportlab==4.4.4 pillow==11.3.0 beautifulsoup4==4.13.5
COPY worker.py /opt/worker.py
ENV HOME=/tmp/home PYTHONDONTWRITEBYTECODE=1
WORKDIR /workspace
ENTRYPOINT ["python", "/opt/worker.py", "serve"]
