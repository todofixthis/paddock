ARG UBUNTU_VERSION=26.04

FROM ubuntu:${UBUNTU_VERSION}

# Each ARG below sits directly above the first step that uses it. Docker hands
# an ARG to every RUN after its declaration, so a pin declared at the top would
# rebuild every layer whenever Renovate bumped it; here a bump rebuilds its own
# step and those after it. The agent comes last: it is bumped most often.

# Prevent interactive prompts during apt installs
ENV DEBIAN_FRONTEND=noninteractive

# Omnigent runs on this Python and needs 3.12 or newer. It runs Claude Code in
# tmux, and needs git.
# renovate: datasource=python-version depName=python versioning=python
ARG PYTHON_VERSION=3.13
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    git \
    software-properties-common \
    tmux \
    && add-apt-repository ppa:deadsnakes/ppa \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
    "python${PYTHON_VERSION}" \
    "python${PYTHON_VERSION}-venv" \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Install Node.js (required for Claude Code)
# renovate: datasource=node-version depName=node versioning=node
ARG NODE_VERSION=26
RUN curl -fsSL "https://deb.nodesource.com/setup_${NODE_VERSION}.x" | bash - \
    && apt-get install -y nodejs \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Install Claude Code, the harness Omnigent drives. Omnigent needs 2.1.161 or
# newer.
# renovate: datasource=npm depName=@anthropic-ai/claude-code
ARG CLAUDE_CODE_VERSION=2.1.352
RUN npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}"

# Install Omnigent into a virtual environment of its own, since Ubuntu's Python
# refuses a system-wide pip install, and link its commands onto PATH. Keep this
# version in step with the server image paddock runs, which is pinned in
# src/paddock/agents/omnigent/__init__.py; Renovate bumps the two together.
#
# paddock passes the agent's name with every build. This image is Omnigent's
# whatever that name is; declaring the argument keeps Docker from warning that
# it went unused.
ARG AGENT=omnigent-claude
# renovate: datasource=pypi depName=omnigent
ARG OMNIGENT_VERSION=0.26.0
RUN "python${PYTHON_VERSION}" -m venv /opt/omnigent \
    && /opt/omnigent/bin/pip install --no-cache-dir "omnigent==${OMNIGENT_VERSION}" \
    && ln -s /opt/omnigent/bin/omnigent /usr/local/bin/omnigent \
    && ln -s /opt/omnigent/bin/omni /usr/local/bin/omni
