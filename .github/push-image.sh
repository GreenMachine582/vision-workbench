#!/usr/bin/env bash
# Push the images that .github/workflows/image.yml built and tested, then join them under one tag.
# Usage: push-image.sh IMAGE VERSION FOLDER [latest]
# FOLDER holds amd64.tar and arm64.tar, each a saved `vision-workbench` image.
set -euo pipefail
image=$1 version=$2 folder=$3 latest=${4:-}

parts=()
for arch in amd64 arm64; do
  docker load --input "$folder/$arch.tar"
  test "$(docker image inspect --format '{{.Architecture}}' vision-workbench)" = "$arch"
  docker tag vision-workbench "$image:$version-$arch"
  docker push "$image:$version-$arch"
  parts+=("$image:$version-$arch")
done

docker buildx imagetools create --tag "$image:$version" "${parts[@]}"
if [ "$latest" = latest ]; then
  docker buildx imagetools create --tag "$image:latest" "$image:$version"
fi

found=$(docker buildx imagetools inspect --raw "$image:$version")
for arch in amd64 arm64; do
  jq -e --arg arch "$arch" 'any(.manifests[]; .platform.architecture == $arch)' <<<"$found"
done
