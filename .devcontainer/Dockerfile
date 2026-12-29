# 開発コンテナのイメージ。Go・Infisical CLI・psql はここで、Python と Node は devcontainer.json の features が入れる。git・sudo は、ベースのイメージにある。
# ログイン情報はイメージに含めない（Claude Code と Infisical のマシン ID は、それぞれ専用の名前付きボリューム。./docker-compose.yml）。
# GPU・torch はここに入れない（Mac の Docker では GPU が使えない。画像認識の学習は Kaggle / Colab、推論は P5 で決める）。
# 地理・画像の依存（GDAL・rasterio など）は、使うと決めた段（docs/plan.md の P1 の結果）で足す。
FROM mcr.microsoft.com/devcontainers/base:trixie

RUN export DEBIAN_FRONTEND=noninteractive \
    && apt-get update -y \
    && apt-get install -y --no-install-recommends curl ca-certificates postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && psql --version

# Go（api/）。api/Dockerfile のビルドと同じイメージから写す。版は api/go.mod と同じ（scripts/verify.sh の repo の段が確かめる）。
COPY --from=golang:1.26.10 /usr/local/go /usr/local/go
ENV PATH=/usr/local/go/bin:$PATH

# Infisical CLI。JobNavi・MixSim の開発コンテナと同じ版・同じ入れ方: 公式のリリース（GitHub の Infisical/cli）の .deb を、公式の checksums.txt の SHA-256 と照合して入れる。
# 上げるときは、公開日を確かめてから、版とハッシュを書き換える（arm64 のハッシュだけを固定している）。資格情報（~/.infisical）はイメージに含めない。
ARG INFISICAL_CLI_VERSION=0.44.11
ARG INFISICAL_CLI_SHA256_ARM64=d6998d7ae0c217aa6a9c2a44025dc3df22725c08e1c7fae19dbd60b4ba63505d
RUN --mount=type=cache,target=/var/cache/infisical-cli-dl,sharing=locked \
    set -eu; \
    case "$(uname -m)" in \
      aarch64 | arm64) arch=arm64; expected="${INFISICAL_CLI_SHA256_ARM64}" ;; \
      *) echo "未対応のアーキテクチャです: $(uname -m)（arm64 のハッシュだけを固定している）" >&2; exit 1 ;; \
    esac; \
    deb="infisical_${INFISICAL_CLI_VERSION}_linux_${arch}.deb"; \
    file="/var/cache/infisical-cli-dl/${deb}"; \
    if [ ! -f "${file}" ]; then \
      curl -fsSL -o "${file}.part" "https://github.com/Infisical/cli/releases/download/v${INFISICAL_CLI_VERSION}/${deb}"; \
      mv "${file}.part" "${file}"; \
    fi; \
    if ! echo "${expected}  ${file}" | sha256sum -c -; then \
      rm -f "${file}"; \
      echo "SHA-256 が一致しません。導入を中止します" >&2; \
      exit 1; \
    fi; \
    dpkg -i "${file}"; \
    HOME=/tmp/infisical-build INFISICAL_DISABLE_TELEMETRY=true INFISICAL_DISABLE_UPDATE_CHECK=true infisical --version; \
    rm -rf /tmp/infisical-build
