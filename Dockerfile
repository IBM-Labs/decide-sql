# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

# The web interface on recorded decisions; no live decider runs inside the container.
#   docker build -t decide-sql .
#   docker run -p 127.0.0.1:8765:8765 decide-sql
# The interface listens on all interfaces inside the container, so that Docker can forward the port; publish it on the
# host's loopback only (it runs any SQL). docs/web-interface.md shows how to add live deciders and the voting listener.
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY src ./src
COPY data ./data
RUN pip install --no-cache-dir -e . && DECIDE_SQL_HOME=/root/.cache/decide-sql python -m decide_sql.cli data build vehicles
ENV DECIDE_SQL_CONFIG=""
EXPOSE 8765
CMD ["decide-sql", "demo", "--host", "0.0.0.0", "--port", "8765"]
