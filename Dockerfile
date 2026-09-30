# Build only through scripts/build-release.py with an immutable release manifest.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG DEBIAN_SNAPSHOT
ARG FFMPEG_VERSION
RUN test -n "$DEBIAN_SNAPSHOT" && test -n "$FFMPEG_VERSION" && \
    rm -f /etc/apt/sources.list.d/debian.sources && \
    printf 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/%s/ bookworm main\n' "$DEBIAN_SNAPSHOT" > /etc/apt/sources.list && \
    apt-get -o Acquire::Check-Valid-Until=false update && \
    apt-get install -y --no-install-recommends "ffmpeg=$FFMPEG_VERSION" ca-certificates coreutils && \
    rm -rf /var/lib/apt/lists/*
WORKDIR /opt/chapters
COPY requirements-linux.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements-linux.lock
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
ARG RECIPE_PATH
COPY examples ./examples
RUN cp "${RECIPE_PATH}" /opt/chapters/recipe.json
RUN pip install --no-deps --no-build-isolation . && useradd --create-home --uid 10001 chapter
ARG ENGINE_HASH
ENV CHAPTER_ENGINE_HASH=${ENGINE_HASH} CHAPTER_RECIPE_PATH=/opt/chapters/recipe.json
USER chapter
ENV PYTHONUNBUFFERED=1 HF_HOME=/home/chapter/.cache/huggingface
CMD ["sleep", "infinity"]
