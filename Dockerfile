FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir ezdxf PyYAML fastapi uvicorn python-multipart itsdangerous httpx pymupdf pytesseract Pillow opencv-python-headless
COPY . .
ENV DC_DATA_DIR=/data PYTHONPATH=/app/backend
VOLUME /data
EXPOSE 8000
CMD ["python", "-m", "drawing_checker", "web", "--host", "0.0.0.0", "--port", "8000"]
