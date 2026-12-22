"""Public Redset by Amazon, CC BY-NC 4.0. https://github.com/amazon-science/redset"""

from concurrent.futures import ThreadPoolExecutor
from urllib.request import urlopen

from benchmarks import WORK

ROOT = WORK / "public-data"
FILES = {
    "provisioned": {117: 506890, 19: 993408, 59: 2211765, 57: 4609683, 135: 5983466},
    "serverless": {106: 472594, 60: 663056, 53: 2168855, 133: 3576408, 0: 6406476},
}


def download(item):
    kind, i, size = item
    path = ROOT / f"{kind}-{i}.parquet"
    if path.exists() and path.stat().st_size == size:
        return
    url = f"https://s3.amazonaws.com/redshift-downloads/redset/{kind}/parts/{i}.parquet"
    with urlopen(url, timeout=65) as response:
        data = response.read(size + 1)
    if len(data) != size or data[:4] != b"PAR1" or data[-4:] != b"PAR1":
        raise ValueError(f"Unexpected file at {url}")
    path.write_bytes(data)
    print(path.name, size, flush=True)


if __name__ == "__main__":
    ROOT.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        list(
            pool.map(
                download,
                [
                    (kind, i, n)
                    for kind, files in FILES.items()
                    for i, n in files.items()
                ],
            )
        )
