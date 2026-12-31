FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
WORKDIR /app
COPY pyproject.toml README.md requirements.txt requirements-data.txt ./
COPY src/ src/
RUN python -m pip install --no-cache-dir -r requirements.txt && python -m pip check
COPY .streamlit/config.toml .streamlit/config.toml
COPY configs/pricing.toml configs/pricing.toml
COPY dashboard/assets/mark.svg dashboard/assets/mark.svg
COPY streamlit_app.py METHODOLOGY.md ./
USER 10001:10001
EXPOSE 8501
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8501/_stcore/health', timeout=3).close()"]
CMD ["python", "-m", "streamlit", "run", "streamlit_app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.fileWatcherType=none"]
