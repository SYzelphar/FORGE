# FORGE sandbox image: runs repository tests and generated tests with no network access.
# Build once (needs network):  docker build -t forge-runner:py312 -f docker/runner.Dockerfile docker
FROM python:3.12-slim

# pytest pinned to the same version FORGE's own test suite uses.
RUN pip install --no-cache-dir pytest==9.2.0 \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin runner

# Non-root by default; FORGE also passes --user 10001:10001 explicitly.
USER 10001:10001
WORKDIR /workspace
