# vision-workbench with the flat-boxes pipeline added. From the repo root:
#   docker build -t vision-workbench .
#   docker build -t flat-boxes examples/flat-boxes
#   docker run --rm flat-boxes validate flat-boxes
FROM vision-workbench
USER root
COPY . /tmp/flat-boxes
RUN pip install --no-cache-dir /tmp/flat-boxes && rm -rf /tmp/flat-boxes
USER vision
