set -x
sudo mkdir -p /mnt/e
df -h /
sudo rm -rf /usr/share/dotnet /usr/local/lib/android /opt/ghc /opt/hostedtoolcache/CodeQL || true
df -h /
URL="https://fileshare.eoir.justice.gov/EOIR%20Case%20Data.zip"
curl -sSIL -m 60 -A "Mozilla/5.0" "$URL"
curl -sSIL -m 60 "https://huggingface.co/datasets/Nason/eoir-database/resolve/main/eoir.duckdb" | grep -iE "HTTP/|content-length|x-linked-size|last-modified|location"
sudo mkdir -p /mnt/e; sudo chmod 777 /mnt/e; mkdir -p results; df -h /mnt/e
start=$(date +%s)
curl -sSL -A "Mozilla/5.0" --retry 3 -o /mnt/e/eoir.zip "$URL"
echo "download seconds: $(( $(date +%s) - start ))"
ls -la /mnt/e/eoir.zip
unzip -l /mnt/e/eoir.zip | tee results/zip-listing.txt
for f in $(unzip -Z1 /mnt/e/eoir.zip | grep -iE '\.(csv|txt)$' | tr ' ' '?'); do
  g=$(echo "$f" | tr '?' ' ')
  echo "=== $g"
  unzip -p /mnt/e/eoir.zip "$g" | head -c 3000 | head -4
  echo "lines: $(unzip -p /mnt/e/eoir.zip "$g" | wc -l)"
done 2>&1 | tee results/headers.txt
df -h /mnt
