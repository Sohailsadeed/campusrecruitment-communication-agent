# Local dev image for JAM v3 backend / agent / rq worker (Linux, sidesteps Windows Smart App Control).
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 git build-essential && rm -rf /var/lib/apt/lists/*
RUN pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128
RUN pip install "setuptools<81" wheel && pip install --no-build-isolation --no-deps openai-whisper==20231117 && pip install numba tqdm more-itertools tiktoken
COPY req-local.txt /tmp/req.txt  # copy of backend/requirements.txt (see README)
RUN grep -v "^openai-whisper" /tmp/req.txt > /tmp/req2.txt && pip install -r /tmp/req2.txt
WORKDIR /app
# Guard: requirements must not replace the CUDA torch build (RTX 5050 = sm_120 needs cu128).
RUN python -c "import torch,sys; print(torch.__version__); sys.exit(0 if '+cu128' in torch.__version__ else 1)"
