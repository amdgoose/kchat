FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends chromium nodejs npm fonts-dejavu-core fonts-liberation ca-certificates git curl wget jq ripgrep zip unzip ffmpeg poppler-utils tesseract-ocr tesseract-ocr-fra tesseract-ocr-eng libreoffice-writer libreoffice-impress libreoffice-calc ghostscript pandoc librsvg2-bin libpango1.0-dev libcairo2-dev pkg-config build-essential rustc cargo musl-tools file fonts-noto-color-emoji gcc-mingw-w64-x86-64-posix binutils-mingw-w64-x86-64 openssh-client netcat-openbsd && rm -rf /var/lib/apt/lists/*
RUN printf '\nHost *\n    ProxyCommand nc -X connect -x 127.0.0.1:8080 %%h %%p\n' >> /etc/ssh/ssh_config
COPY runtime-requirements.txt /opt/runtime-requirements.txt
RUN pip install --no-cache-dir -r /opt/runtime-requirements.txt
RUN pip install --no-cache-dir playwright==1.55.0 pandas==2.3.2 openpyxl==3.1.5 python-docx==1.2.0 python-pptx==1.0.2 reportlab==5.0.1 pillow==12.2.0 beautifulsoup4==4.13.5 pypdf==6.13.0 pdfplumber==0.11.9 pymupdf==1.28.2 pypdfium2==4.30.0 ipykernel==6.30.1 jsonschema==4.25.1 matplotlib==3.10.8 plotly==6.3.0 scipy==1.16.2 lxml==6.0.2 cairosvg==2.8.2 mammoth==1.10.0
ADD core-runtime.tar /opt/hermes-agent/
RUN pip install --no-cache-dir mcp==2.0.0 httpx2==2.7.0 starlette==1.3.1
RUN pip install --no-cache-dir dnspython==2.9.0
RUN python -c "import site;from pathlib import Path;Path(site.getsitepackages()[0]+'/hermes-runtime.pth').write_text('/opt/hermes-agent\\n/opt\\n')"
RUN ln -s /opt/hermes-skills/bundled /opt/hermes-agent/skills && ln -s /opt/hermes-skills/optional /opt/hermes-agent/optional-skills
COPY hermes-cli-entry /usr/local/bin/hermes
RUN chmod +x /usr/local/bin/hermes
COPY worker.py worker_parity.py private_dns.py /opt/
COPY native-schemas.json /opt/native-schemas.json
ENV CARGO_HOME=/workspace/.cargo CARGO_TARGET_DIR=/workspace/.build/cargo TMPDIR=/workspace/.tmp PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
COPY configure_playwright.py /opt/configure_playwright.py
COPY application_build.py application_project.py application_smoke.py /opt/
RUN python /opt/configure_playwright.py
ENV HOME=/tmp/home HERMES_HOME=/tmp/home/.hermes PYTHONPATH=/opt:/opt/hermes-agent:/workspace/.packages PYTHONDONTWRITEBYTECODE=1 HTTP_PROXY=http://127.0.0.1:8080 HTTPS_PROXY=http://127.0.0.1:8080 NO_PROXY=127.0.0.1,localhost PIP_TARGET=/workspace/.packages npm_config_proxy=http://127.0.0.1:8080 npm_config_https_proxy=http://127.0.0.1:8080 npm_config_prefix=/workspace/.tools PATH=/workspace/.tools/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin
WORKDIR /workspace
ENTRYPOINT ["python", "/opt/worker.py", "serve"]

COPY install_rust_windows.py /opt/install_rust_windows.py
RUN python /opt/install_rust_windows.py
ENV CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix

COPY desktop_scaffold.py /opt/desktop_scaffold.py
COPY desktop-templates /opt/desktop-templates
