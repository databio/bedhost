FROM python:3.13-slim
LABEL authors="Oleksandr Khoroshevskyi, Nathan Sheffield"

# gcc/build-essential/python3-dev: hnswlib build (geniml); libpq-dev: postgres; git: git deps;
# libjemalloc2: allocator preloaded below (less memory growth than glibc malloc)
RUN apt-get update \
 && apt-get install -y --no-install-recommends gcc build-essential python3-dev libpq-dev git libjemalloc2 \
 && rm -rf /var/lib/apt/lists/*

# UCSC bigBedToBed for the /v1/bed/{id}/regions route (needs only libc)
ADD --chmod=755 https://hgdownload.soe.ucsc.edu/admin/exe/linux.x86_64/bigBedToBed /usr/local/bin/bigBedToBed

ENV HNSWLIB_NO_NATIVE=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN pip install --no-cache-dir --upgrade pip uv

WORKDIR /app
# Install deps before copying the full source so the dep layer caches
COPY pyproject.toml /app/pyproject.toml

# Install dependencies only (from pyproject.toml), NOT bedhost itself: the app
# runs from the /app source tree copied below (uvicorn bedhost.main:app), and
# the version is read from bedhost/_version.py, so bedhost is intentionally not
# installed as a distribution here. Every embedding model runs on an
# embedding server, so the image has no torch (container-smoke.sh checks).
# --extra mcp: serve the MCP server at /mcp.
# WITH_UMAP=true adds the umap extra for method=umap on /v1/bed/umap (about 400 MB;
# also set path.umap_model). Off by default.
ARG WITH_UMAP=false
RUN uv pip install -r pyproject.toml --extra mcp $( [ "$WITH_UMAP" = true ] && echo --extra umap ) \
    --system --no-cache-dir --compile-bytecode

COPY . /app
RUN python -m compileall -q /app/bedhost

# Unprivileged runtime user. /app and site-packages stay root-owned (read-only to the app).
RUN useradd --system --uid 10001 --user-group --create-home --home-dir /home/bedhost --shell /usr/sbin/nologin bedhost
# telltale's SQLite file; production mounts a volume here (deployment/task_defs/port81.json)
RUN install -d -o bedhost -g bedhost /var/lib/telltale
# NUMBA_CACHE_DIR: a UMAP model (WITH_UMAP=true) compiles numba code on first use
ENV HOME=/home/bedhost \
    NUMBA_CACHE_DIR=/home/bedhost/.cache/numba \
    LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libjemalloc.so.2
USER bedhost

EXPOSE 8000
CMD ["uvicorn", "bedhost.main:app", "--host", "0.0.0.0", "--port", "8000"]
