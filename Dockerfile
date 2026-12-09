FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-kor poppler-utils && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

RUN pip install --no-cache-dir 'onnxruntime>=1.20,<2' 'tokenizers>=0.21,<1'

ARG MODEL_REV=2c4055b12046f11709e9df2c122e59ffbdc2f900

RUN mkdir -p /opt/folio-model && python -c "import urllib.request as u; base='https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/resolve/'+'${MODEL_REV}'+'/'; u.urlretrieve(base+'tokenizer.json','/opt/folio-model/tokenizer.json'); u.urlretrieve(base+'onnx/model_quantized.onnx','/opt/folio-model/model.onnx')"

RUN apt-get update && apt-get install -y --no-install-recommends poppler-data fonts-noto-cjk && rm -rf /var/lib/apt/lists/*

RUN apt-get update && apt-get install -y --no-install-recommends libreoffice-impress && rm -rf /var/lib/apt/lists/*

ENV FOLIO_MODEL=/opt/folio-model

RUN useradd --create-home --uid 10001 folio && mkdir -p /data /auth && chown folio:folio /data /auth

COPY folio folio

COPY static static

USER folio

CMD ["python","-m","uvicorn","folio.web:build","--factory","--host","0.0.0.0","--port","8765","--no-access-log"]





FROM runtime AS personal

COPY --chown=folio:folio ["design/Folio 인터랙티브 디자인.html", "/app/static/index.html"]
RUN python -c "from pathlib import Path; p=Path('/app/static/index.html'); s=p.read_text(); assert s.count('data-folio=\\\"design\\\"')==1; p.write_text(s.replace('data-folio=\\\"design\\\"','data-folio=\\\"personal\\\"'))"



FROM runtime AS classic

